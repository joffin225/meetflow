"""Decision extraction. Proposals are kept but never promoted to decisions automatically."""
from __future__ import annotations

from sqlalchemy import delete

from backend.core.config import get_settings
from backend.schemas.llm_outputs import LLMDecisions
from backend.services.evidence_service import evidence_payload, similarity, validate_evidence
from backend.services.llm_service import run_structured
from backend.services.transcript_service import build_context
from database.connection import session_scope
from database.models import MeetingDecision


def extract_decisions(meeting_id: str, progress=None) -> int:
    with session_scope() as db:
        ctx = build_context(db, meeting_id, get_settings().llm.max_chunk_chars)
    collected: list[dict] = []
    run_id = None
    for i in range(len(ctx.chunks)):
        if progress:
            progress(i / len(ctx.chunks), f"Extracting decisions from part {i + 1} of {len(ctx.chunks)}")
        out, run_id = run_structured(
            stage="decision_extraction", prompt_name="decision_extraction", schema=LLMDecisions, meeting_id=meeting_id,
            variables={"meeting_date": ctx.meeting_date.isoformat(), "speakers": ctx.speakers_description,
                       "transcript": ctx.chunk_text(i)})
        collected.extend(d.model_dump() for d in out.decisions)

    merged: list[dict] = []
    for d in collected:
        twin = next((m for m in merged if similarity(m["description"], d["description"]) >= 0.85), None)
        if twin:
            twin["evidence_segments"] = list(dict.fromkeys(twin["evidence_segments"] + d["evidence_segments"]))
            if d["category"] == "decision" and d["certainty"] == "confirmed":
                twin.update(category="decision", certainty="confirmed")
        else:
            merged.append(d)

    with session_scope() as db:
        # idempotent retries: replace earlier AI output that no human has touched
        db.execute(delete(MeetingDecision).where(MeetingDecision.meeting_id == meeting_id,
                                                 MeetingDecision.created_by == "ai",
                                                 MeetingDecision.is_human_edited.is_(False)))
        for d in merged:
            valid, flags = validate_evidence(d["evidence_segments"], d.get("supporting_quote"), ctx.seg_map)
            status = "confirmed" if d["category"] == "decision" and d["certainty"] == "confirmed" and valid else "uncertain"
            decided_by = d.get("decided_by")
            if decided_by in ctx.names and ctx.names[decided_by]:
                decided_by = f"{ctx.names[decided_by]} ({decided_by})"
            db.add(MeetingDecision(meeting_id=meeting_id, description=d["description"], category=d["category"],
                                   status=status, decided_by=decided_by,
                                   evidence=evidence_payload(valid, d.get("supporting_quote"), ctx.seg_map),
                                   flags=flags, created_by="ai", model_run_id=run_id))
    return len(merged)
