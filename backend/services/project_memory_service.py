"""Cross-meeting intelligence: link new action items to existing project tasks instead of duplicating them.

When a new item looks like an existing task, it is flagged `possible_update_of_existing_task` with the proposed
changes (new deadline, new owner). A human then merges it, which updates the existing task and records the
original value, the revised value, the meeting where it changed and who confirmed it in task_history.
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai.llm.embeddings import cosine, get_embedder
from backend.core.errors import Conflict, NotFound
from backend.repositories import tasks as task_repo
from backend.services.evidence_service import UNASSIGNED, similarity
from database.connection import session_scope
from database.models import ActionItem

MATCH_THRESHOLD = 0.6
EMBED_THRESHOLD = 0.82


def compare_with_project(meeting_id: str, progress=None) -> int:
    with session_scope() as db:
        new_items = list(db.scalars(select(ActionItem).where(ActionItem.meeting_id == meeting_id,
                                                             ActionItem.status == "pending_approval")))
        if not new_items:
            return 0
        project_id = new_items[0].project_id
        existing = list(db.scalars(select(ActionItem).where(ActionItem.project_id == project_id,
                                                            ActionItem.meeting_id != meeting_id,
                                                            ActionItem.status.in_(["approved", "pending_approval"]))))
        if not existing:
            return 0
        embed_scores = _embedding_scores(new_items, existing)
        linked = 0
        for item in new_items:
            best, best_score = None, 0.0
            for t in existing:
                lexical = similarity(item.description, t.description)
                semantic = embed_scores.get((item.id, t.id), 0.0)
                if lexical < MATCH_THRESHOLD and semantic < EMBED_THRESHOLD:
                    continue
                score = max(lexical, semantic)
                if score > best_score:
                    best, best_score = t, score
            if not best:
                continue
            changes = {}
            if item.deadline_date and item.deadline_date != best.deadline_date:
                changes["deadline_date"] = {"old": _iso(best.deadline_date), "new": _iso(item.deadline_date),
                                            "old_expression": best.deadline_expression,
                                            "new_expression": item.deadline_expression}
            if _is_named(item.owner_name) and item.owner_name.lower() != (best.owner_name or "").lower():
                changes["owner_name"] = {"old": best.owner_name, "new": item.owner_name}
            item.related_task_id = best.id
            item.proposed_changes = {"similarity": round(best_score, 2), **changes}
            flags = [f for f in (item.flags or []) if f != "possible_update_of_existing_task"]
            item.flags = flags + ["possible_update_of_existing_task"]
            linked += 1
        return linked


def _iso(d):
    return d.isoformat() if d else None


def _is_named(owner: str | None) -> bool:
    """A real person's name, not 'Unassigned' or an unmapped diarization label like SPEAKER_02."""
    return bool(owner) and owner != UNASSIGNED and not re.fullmatch(r"SPEAKER_\d+", owner)


def _embedding_scores(new_items: list[ActionItem], existing: list[ActionItem]) -> dict[tuple[str, str], float]:
    embedder = get_embedder()
    if not embedder:
        return {}
    try:
        vecs = embedder.embed([t.description for t in new_items] + [t.description for t in existing])
    except Exception:  # noqa: BLE001 - embeddings are optional
        return {}
    a, b = vecs[: len(new_items)], vecs[len(new_items):]
    return {(n.id, e.id): cosine(a[i], b[j]) for i, n in enumerate(new_items) for j, e in enumerate(existing)}


def merge_into(db: Session, source_ids: list[str], target_id: str, *, apply_changes: bool, confirmed_by: str = "user",
               reason: str | None = None) -> ActionItem:
    target = db.get(ActionItem, target_id)
    if not target:
        raise NotFound(f"Task {target_id} not found")
    for sid in source_ids:
        if sid == target_id:
            continue
        src = db.get(ActionItem, sid)
        if not src:
            raise NotFound(f"Task {sid} not found")
        if src.project_id != target.project_id:
            raise Conflict("Tasks belong to different projects")
        why = reason or (src.evidence or {}).get("quote") or f"Merged from {sid}"
        if apply_changes:
            changes = {}
            if src.deadline_date and src.deadline_date != target.deadline_date:
                changes.update(deadline_date=src.deadline_date, deadline_expression=src.deadline_expression,
                               deadline_status=src.deadline_status)
            if _is_named(src.owner_name) and src.owner_name != target.owner_name:
                changes.update(owner_name=src.owner_name, owner_status=src.owner_status,
                               owner_speaker_id=src.owner_speaker_id if src.meeting_id == target.meeting_id else None)
            task_repo.apply_changes(db, target, changes, changed_by=confirmed_by, meeting_id=src.meeting_id, reason=why)
        ev = dict(target.evidence or {})
        linked = list(ev.get("linked_evidence", []))
        linked.append({"task_id": src.id, "meeting_id": src.meeting_id, **(src.evidence or {})})
        ev["linked_evidence"] = linked
        target.evidence = ev
        task_repo.apply_changes(db, src, {"status": "merged", "duplicate_of": target.id}, changed_by=confirmed_by,
                                meeting_id=src.meeting_id, reason=f"Merged into {target.id}")
    db.flush()
    return target
