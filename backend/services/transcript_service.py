"""Transcript review (corrections, approval, speaker mapping) and LLM-ready transcript context."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.errors import NotFound, ValidationFailed
from backend.repositories import transcripts as repo
from database.models import ActionItem, Meeting, Participant, Speaker


def fmt_ts(seconds: float | None) -> str:
    s = int(seconds or 0)
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}:{s % 60:02d}"


def save_corrections(db: Session, meeting_id: str, edits: list[dict], note: str | None = None):
    """Create a new 'corrected' version from the latest version with the edits applied."""
    base = repo.get_version(db, meeting_id, "latest")
    segments = repo.segment_dicts(base)
    by_id = {s["segment_id"]: s for s in segments}
    changed = 0
    for e in edits:
        seg = by_id.get(e["segment_id"])
        if not seg:
            raise ValidationFailed(f"Unknown segment {e['segment_id']}")
        for key in ("text", "speaker_id"):
            if e.get(key) is not None and e[key] != seg[key]:
                seg[key] = e[key].strip() if key == "text" else e[key]
                seg["is_corrected"] = True
                changed += 1
    if not changed:
        return base, 0
    version = repo.create_version(db, meeting_id, "corrected", segments, created_by="user",
                                  note=note or f"{changed} correction(s) on v{base.version}",
                                  asr_model=base.asr_model, diarization_model=base.diarization_model,
                                  language=base.language)
    _ensure_speakers(db, meeting_id, segments)
    return version, changed


def approve(db: Session, meeting_id: str, approved_by: str = "user"):
    base = repo.get_version(db, meeting_id, "latest")
    if base.kind == "approved":
        return base
    version = repo.create_version(db, meeting_id, "approved", repo.segment_dicts(base), created_by=approved_by,
                                  note=f"Approved from v{base.version}", asr_model=base.asr_model,
                                  diarization_model=base.diarization_model, language=base.language)
    meeting = db.get(Meeting, meeting_id)
    if meeting and meeting.kind == "meeting" and meeting.status in {"awaiting_transcript_review", "transcribed"}:
        meeting.status = "transcript_approved"
    return version


def _ensure_speakers(db: Session, meeting_id: str, segments: list[dict]) -> None:
    existing = {s.speaker_id for s in db.scalars(select(Speaker).where(Speaker.meeting_id == meeting_id))}
    for spk in {s["speaker_id"] for s in segments} - existing:
        db.add(Speaker(meeting_id=meeting_id, speaker_id=spk))


def update_speakers(db: Session, meeting_id: str, mappings: list[dict]) -> list[Speaker]:
    meeting = db.get(Meeting, meeting_id)
    if not meeting:
        raise NotFound(f"Meeting {meeting_id} not found")
    speakers = {s.speaker_id: s for s in db.scalars(select(Speaker).where(Speaker.meeting_id == meeting_id))}
    for m in mappings:
        sp = speakers.get(m["speaker_id"])
        if not sp:
            sp = Speaker(meeting_id=meeting_id, speaker_id=m["speaker_id"])
            db.add(sp)
            speakers[sp.speaker_id] = sp
        sp.display_name = (m.get("display_name") or "").strip() or None
        sp.participant_name = (m.get("participant_name") or "").strip() or None
        sp.confirmed = bool(m.get("confirmed")) and bool(sp.participant_name or sp.display_name)
        if sp.participant_name and meeting.kind == "meeting":
            exists = db.scalars(select(Participant).where(Participant.project_id == meeting.project_id,
                                                          Participant.name == sp.participant_name)).first()
            if not exists:
                db.add(Participant(project_id=meeting.project_id, name=sp.participant_name, role=sp.display_name))
        if sp.confirmed and sp.participant_name:
            _name_tasks_owned_by(db, meeting_id, sp.speaker_id, sp.participant_name)
    db.flush()
    return sorted(speakers.values(), key=lambda s: s.speaker_id)


def _name_tasks_owned_by(db: Session, meeting_id: str, speaker_id: str, name: str) -> None:
    """Once a voice is confirmed as a person, tasks still labelled with the raw speaker id get the real name."""
    from backend.repositories.tasks import apply_changes

    tasks = db.scalars(select(ActionItem).where(ActionItem.meeting_id == meeting_id,
                                                ActionItem.owner_speaker_id == speaker_id))
    for t in tasks:
        if t.owner_name == speaker_id:
            apply_changes(db, t, {"owner_name": name}, meeting_id=meeting_id,
                          reason=f"{speaker_id} identified as {name}", human=False)
        if "speaker_identity_unconfirmed" in (t.flags or []):
            t.flags = [f for f in t.flags if f != "speaker_identity_unconfirmed"]


def speaker_label(speaker_id: str, names: dict[str, str | None]) -> str:
    name = names.get(speaker_id)
    return f"{speaker_id} ({name})" if name else speaker_id


def format_for_llm(segments: list[dict], names: dict[str, str | None]) -> str:
    return "\n".join(f"[{s['segment_id']} {fmt_ts(s['start_time'])} {speaker_label(s['speaker_id'], names)}] {s['text']}"
                     for s in segments)


def chunk_segments(segments: list[dict], names: dict[str, str | None], max_chars: int) -> list[list[dict]]:
    """Split the transcript into context-sized windows at segment boundaries (topic_segmentation stage)."""
    chunks: list[list[dict]] = [[]]
    size = 0
    for s in segments:
        line = len(s["text"]) + 40
        if chunks[-1] and size + line > max_chars:
            chunks.append([])
            size = 0
        chunks[-1].append(s)
        size += line
    return [c for c in chunks if c]


@dataclass
class LLMContext:
    meeting_id: str
    project_id: str
    project_name: str
    title: str
    meeting_date: date
    duration_s: float | None
    transcript_version: int
    segments: list[dict]
    seg_map: dict[str, dict]
    names: dict[str, str | None]
    confirmed: set[str]
    chunks: list[list[dict]] = field(default_factory=list)

    @property
    def transcript_text(self) -> str:
        return " ".join(s["text"] for s in self.segments)

    @property
    def speakers_description(self) -> str:
        parts = []
        for spk in sorted({s["speaker_id"] for s in self.segments}):
            name = self.names.get(spk)
            if name:
                parts.append(f"{spk} = {name}" + ("" if spk in self.confirmed else " (unconfirmed)"))
            else:
                parts.append(f"{spk} = name unknown")
        return "; ".join(parts)

    def chunk_text(self, i: int) -> str:
        return format_for_llm(self.chunks[i], self.names)


def build_context(db: Session, meeting_id: str, max_chars: int) -> LLMContext:
    meeting = db.get(Meeting, meeting_id)
    if not meeting:
        raise NotFound(f"Meeting {meeting_id} not found")
    version = repo.get_version(db, meeting_id, "working")
    segments = repo.segment_dicts(version)
    if not segments:
        raise ValidationFailed("The transcript is empty; nothing to analyse", code="empty_transcript")
    names, confirmed = repo.speaker_names(db, meeting_id)
    ctx = LLMContext(meeting_id=meeting_id, project_id=meeting.project_id, project_name=meeting.project.name,
                     title=meeting.title, meeting_date=meeting.meeting_date or meeting.created_at.date(),
                     duration_s=meeting.duration_s, transcript_version=version.version, segments=segments,
                     seg_map={s["segment_id"]: s for s in segments}, names=names, confirmed=confirmed)
    ctx.chunks = chunk_segments(segments, names, max_chars)
    return ctx
