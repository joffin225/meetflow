"""Transcript versions: original ASR output is never overwritten; corrections and approvals are new versions."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.core.errors import NotFound
from database.models import Speaker, TranscriptSegment, TranscriptVersion


def list_versions(db: Session, meeting_id: str) -> list[TranscriptVersion]:
    return list(db.scalars(select(TranscriptVersion).where(TranscriptVersion.meeting_id == meeting_id)
                           .order_by(TranscriptVersion.version)))


def get_version(db: Session, meeting_id: str, which: str | int = "latest") -> TranscriptVersion:
    """which: 'latest' | 'original' | 'corrected' | 'approved' | 'working' | <version number>."""
    q = select(TranscriptVersion).where(TranscriptVersion.meeting_id == meeting_id)
    if isinstance(which, int) or (isinstance(which, str) and which.isdigit()):
        q = q.where(TranscriptVersion.version == int(which))
    elif which in {"original", "corrected", "approved"}:
        q = q.where(TranscriptVersion.kind == which)
    elif which == "working":
        approved = db.scalars(q.where(TranscriptVersion.kind == "approved").order_by(TranscriptVersion.version.desc())).first()
        if approved:
            return approved
    v = db.scalars(q.order_by(TranscriptVersion.version.desc())).first()
    if not v:
        raise NotFound(f"No transcript ({which}) for meeting {meeting_id}", code="transcript_not_found")
    return v


def has_transcript(db: Session, meeting_id: str) -> bool:
    return bool(db.scalar(select(func.count()).select_from(TranscriptVersion).where(TranscriptVersion.meeting_id == meeting_id)))


def segment_dicts(version: TranscriptVersion) -> list[dict]:
    return [{
        "segment_id": s.segment_id, "speaker_id": s.speaker_id, "start_time": s.start_time, "end_time": s.end_time,
        "text": s.text, "language": s.language, "confidence": s.confidence, "is_corrected": s.is_corrected,
        "version": s.version,
    } for s in sorted(version.segments, key=lambda s: (s.start_time, s.segment_id))]


def create_version(db: Session, meeting_id: str, kind: str, segments: list[dict], *, created_by: str,
                   note: str | None = None, asr_model: str | None = None, diarization_model: str | None = None,
                   language: str | None = None) -> TranscriptVersion:
    current = db.scalar(select(func.max(TranscriptVersion.version)).where(TranscriptVersion.meeting_id == meeting_id)) or 0
    version = TranscriptVersion(meeting_id=meeting_id, version=current + 1, kind=kind, created_by=created_by, note=note,
                                asr_model=asr_model, diarization_model=diarization_model, language=language)
    db.add(version)
    db.flush()
    for s in segments:
        db.add(TranscriptSegment(
            transcript_version_id=version.id, meeting_id=meeting_id, segment_id=s["segment_id"],
            speaker_id=s["speaker_id"], start_time=s["start_time"], end_time=s["end_time"], text=s["text"],
            language=s.get("language"), confidence=s.get("confidence"), is_corrected=s.get("is_corrected", False),
            version=version.version,
        ))
    db.flush()
    db.refresh(version)
    return version


def speaker_names(db: Session, meeting_id: str) -> tuple[dict[str, str | None], set[str]]:
    """Return ({speaker_id: participant/display name or None}, {confirmed speaker ids})."""
    names: dict[str, str | None] = {}
    confirmed: set[str] = set()
    for sp in db.scalars(select(Speaker).where(Speaker.meeting_id == meeting_id)):
        names[sp.speaker_id] = sp.participant_name or sp.display_name or None
        if sp.confirmed:
            confirmed.add(sp.speaker_id)
    return names, confirmed
