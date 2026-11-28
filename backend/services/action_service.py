"""Action-item extraction (LLM) and evidence validation (deterministic) as two separate stages."""
from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import select

from backend.core.config import get_settings
from backend.repositories import tasks as task_repo
from backend.schemas.llm_outputs import LLMActions
from backend.services import evidence_service as ev
from backend.services.llm_service import run_structured
from backend.services.media_service import storage_dir
from backend.services.transcript_service import build_context
from database.connection import session_scope
from database.models import ActionItem


def raw_path(meeting_id: str) -> Path:
    return storage_dir("transcripts", meeting_id) / "actions_raw.json"


def extract_actions(meeting_id: str, progress=None) -> int:
    """Stage `action_extraction`: ask the LLM, save raw candidates as a checkpoint."""
    with session_scope() as db:
        ctx = build_context(db, meeting_id, get_settings().llm.max_chunk_chars)
    raw: list[dict] = []
    run_id = None
    for i in range(len(ctx.chunks)):
        if progress:
            progress(i / len(ctx.chunks), f"Extracting action items from part {i + 1} of {len(ctx.chunks)}")
        out, run_id = run_structured(
            stage="action_extraction", prompt_name="action_extraction", schema=LLMActions, meeting_id=meeting_id,
            variables={"meeting_date": ctx.meeting_date.isoformat(), "speakers": ctx.speakers_description,
                       "transcript": ctx.chunk_text(i)})
        offset = len(raw)
        for a in out.action_items:
            item = a.model_dump()
            item["depends_on"] = [offset + d for d in item["depends_on"] if 0 <= d < len(out.action_items)]
            raw.append(item)
    raw_path(meeting_id).write_text(json.dumps({"model_run_id": run_id, "transcript_version": ctx.transcript_version,
                                                "items": raw}, ensure_ascii=False))
    return len(raw)


def validate_and_store(meeting_id: str, progress=None) -> dict:
    """Stage `evidence_validation`: apply the assignment rules and persist tasks as pending_approval."""
    settings = get_settings()
    data = json.loads(raw_path(meeting_id).read_text())
    with session_scope() as db:
        ctx = build_context(db, meeting_id, settings.llm.max_chunk_chars)
    transcript_text = ctx.transcript_text

    candidates: list[dict] = []
    for i, a in enumerate(data["items"]):
        valid, flags = ev.validate_evidence(a.get("evidence_segments", []), a.get("supporting_quote"), ctx.seg_map)
        evidence_text = " ".join(ctx.seg_map[s]["text"] for s in valid)
        owner, owner_spk, owner_status, oflags = ev.validate_owner(
            a.get("owner"), a.get("owner_speaker_id"), a.get("commitment_status", "unclear"),
            transcript_text, ctx.names, ctx.confirmed)
        expr, resolved, dstatus, dflags = ev.validate_deadline(a.get("deadline_expression"), evidence_text,
                                                               transcript_text, ctx.meeting_date)
        flags = flags + oflags + dflags
        if a.get("statement_type") == "inferred":
            flags.append("inferred_task")
        if a.get("commitment_status") == "proposed":
            flags.append("proposed_not_accepted")
        mentioned = a.get("mentioned_by_speaker_id")
        candidates.append({
            "index": i, "description": a["description"].strip(), "owner_name": owner, "owner_speaker_id": owner_spk,
            "owner_status": owner_status, "mentioned_by_speaker_id": mentioned if mentioned in ctx.names else None,
            "deadline_expression": expr, "deadline_date": resolved, "deadline_status": dstatus,
            "priority": a.get("priority", "medium"), "commitment_status": a.get("commitment_status", "unclear"),
            "statement_type": a.get("statement_type", "explicit"), "depends_on": a.get("depends_on", []),
            "evidence": ev.evidence_payload(valid, a.get("supporting_quote"), ctx.seg_map),
            "confidence": ev.adjust_confidence(a.get("confidence"), flags), "flags": flags,
        })

    duplicates = ev.find_duplicates(candidates)
    for dup_idx, orig_idx in duplicates.items():
        orig, dup = candidates[orig_idx], candidates[dup_idx]
        orig["evidence"]["segment_ids"] = list(dict.fromkeys(orig["evidence"]["segment_ids"] + dup["evidence"]["segment_ids"]))
    kept =[c for k, c in enumerate(candidates) if k not in duplicates]
    for i, j, kind in ev.find_contradictions(kept):
        for c in (kept[i], kept[j]):
            if f"contradictory_commitment:{kind}" not in c["flags"]:
                c["flags"].append(f"contradictory_commitment:{kind}")

    with session_scope() as db:
        existing = list(db.scalars(select(ActionItem).where(ActionItem.meeting_id == meeting_id)))
        # idempotent re-runs: remove previous untouched AI suggestions, keep anything a human approved or edited
        for t in existing:
            if t.origin == "ai" and t.status == "pending_approval" and not t.is_human_edited:
                db.delete(t)
        kept_existing = [t for t in existing if not (t.origin == "ai" and t.status == "pending_approval" and not t.is_human_edited)]
        db.flush()

        index_to_id: dict[int, str] = {}
        created: list[ActionItem] = []
        skipped = 0
        for c in kept:
            twin = next((t for t in kept_existing if ev.similarity(t.description, c["description"]) >= 0.85), None)
            if twin:
                index_to_id[c["index"]] = twin.id
                skipped += 1
                continue
            item = ActionItem(
                meeting_id=meeting_id, project_id=ctx.project_id, description=c["description"],
                owner_name=c["owner_name"], owner_speaker_id=c["owner_speaker_id"], owner_status=c["owner_status"],
                mentioned_by_speaker_id=c["mentioned_by_speaker_id"], deadline_expression=c["deadline_expression"],
                deadline_date=c["deadline_date"], deadline_status=c["deadline_status"], priority=c["priority"],
                commitment_status=c["commitment_status"], statement_type=c["statement_type"],
                status="pending_approval", evidence=c["evidence"], confidence=c["confidence"], flags=c["flags"],
                origin="ai", model_run_id=data.get("model_run_id"))
            db.add(item)
            db.flush()
            index_to_id[c["index"]] = item.id
            task_repo.record(db, item.id, "created", None, "pending_approval", changed_by="ai", meeting_id=meeting_id,
                             reason="Extracted from meeting transcript")
            created.append(item)
            c["_item"] = item
        for dup_idx, orig_idx in duplicates.items():
            if candidates[orig_idx]["index"] in index_to_id:
                index_to_id[candidates[dup_idx]["index"]] = index_to_id[candidates[orig_idx]["index"]]
        for c in kept:
            item = c.get("_item")
            if item is not None:
                deps = [index_to_id[d] for d in c["depends_on"] if d in index_to_id and index_to_id[d] != item.id]
                item.dependencies = list(dict.fromkeys(deps))
    return {"created": len(created), "duplicates_merged": len(duplicates), "already_present": skipped}


def create_manual(db, meeting_id: str, project_id: str, payload: dict, seg_map: dict[str, dict]) -> ActionItem:
    valid, flags = ev.validate_evidence(payload.get("evidence_segment_ids", []), None, seg_map)
    owner = (payload.get("owner_name") or "").strip() or ev.UNASSIGNED
    item = ActionItem(
        meeting_id=meeting_id, project_id=project_id, description=payload["description"], owner_name=owner,
        owner_status="unassigned" if owner == ev.UNASSIGNED else "confirmed",
        deadline_expression=payload.get("deadline_expression"), deadline_date=payload.get("deadline_date"),
        deadline_status="confirmed" if payload.get("deadline_date") else "none", priority=payload.get("priority", "medium"),
        commitment_status="accepted", statement_type="explicit", status="pending_approval",
        evidence=ev.evidence_payload(valid, None, seg_map), confidence=None,
        flags=[f for f in flags if f != "no_evidence"] + (["added_manually_without_evidence"] if not valid else []),
        origin="user", is_human_edited=True)
    db.add(item)
    db.flush()
    task_repo.record(db, item.id, "created", None, "pending_approval", changed_by="user", meeting_id=meeting_id,
                     reason="Added manually")
    return item
