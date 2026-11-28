"""Meeting summary and minutes generation (map over transcript windows, then merge)."""
from __future__ import annotations

import json

from sqlalchemy import func, select

from backend.core.config import get_settings
from backend.schemas.llm_outputs import LLMMinutes
from backend.services.llm_service import run_structured
from backend.services.transcript_service import LLMContext, build_context
from database.connection import session_scope
from database.models import MeetingSummary


def _clean_refs(content: dict, valid: set[str]) -> dict:
    for key in ("discussion_topics", "risks", "open_questions"):
        for item in content.get(key, []):
            item["source_segments"] = [s for s in item.get("source_segments", []) if s in valid]
    return content


def generate_minutes(meeting_id: str, progress=None) -> int:
    settings = get_settings()
    with session_scope() as db:
        ctx: LLMContext = build_context(db, meeting_id, settings.llm.max_chunk_chars)
    n = len(ctx.chunks)
    partials: list[LLMMinutes] = []
    run_id = None
    for i in range(n):
        if progress:
            progress(i / (n + (1 if n > 1 else 0)), f"Summarising part {i + 1} of {n}")
        result, run_id = run_structured(
            stage="summary_generation", prompt_name="meeting_summary", schema=LLMMinutes, meeting_id=meeting_id,
            variables={"meeting_title": ctx.title, "meeting_date": ctx.meeting_date.isoformat(),
                       "speakers": ctx.speakers_description, "transcript": ctx.chunk_text(i),
                       "part_note": f"This is part {i + 1} of {n} of the meeting." if n > 1 else ""})
        partials.append(result)
    if n > 1:
        if progress:
            progress(n / (n + 1), "Merging partial minutes")
        merged, run_id = run_structured(
            stage="summary_generation", prompt_name="minutes_merge", schema=LLMMinutes, meeting_id=meeting_id,
            variables={"meeting_title": ctx.title,
                       "partials": json.dumps([p.model_dump() for p in partials], ensure_ascii=False)})
    else:
        merged = partials[0]

    content = _clean_refs(merged.model_dump(), set(ctx.seg_map))
    speakers = sorted({s["speaker_id"] for s in ctx.segments})
    content["meeting_info"] = {
        "title": ctx.title,
        "generated_title": merged.title,
        "date": ctx.meeting_date.isoformat(),
        "participants": [ctx.names.get(s) or s for s in speakers],
        "duration_minutes": round((ctx.duration_s or 0) / 60, 1),
        "project": ctx.project_name,
    }
    with session_scope() as db:
        current = db.scalar(select(func.max(MeetingSummary.version)).where(MeetingSummary.meeting_id == meeting_id)) or 0
        db.add(MeetingSummary(meeting_id=meeting_id, version=current + 1, content=content, created_by="ai",
                              transcript_version=ctx.transcript_version, model_run_id=run_id))
    return current + 1
