from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.api.meetings import get_meeting
from backend.repositories import transcripts as repo
from backend.schemas.api import (SegmentOut, SpeakerMappingIn, SpeakerOut, TranscriptCorrection, TranscriptOut,
                                 TranscriptVersionOut)
from backend.services import transcript_service
from database.connection import get_db
from database.models import Speaker

router = APIRouter(tags=["transcripts"])


def _transcript(db: Session, meeting_id: str, version: str) -> TranscriptOut:
    v = repo.get_version(db, meeting_id, version)
    speakers = db.scalars(select(Speaker).where(Speaker.meeting_id == meeting_id).order_by(Speaker.speaker_id))
    return TranscriptOut(meeting_id=meeting_id, version=TranscriptVersionOut.model_validate(v),
                         versions=[TranscriptVersionOut.model_validate(x) for x in repo.list_versions(db, meeting_id)],
                         speakers=[SpeakerOut.model_validate(s) for s in speakers],
                         segments=[SegmentOut.model_validate(s) for s in sorted(v.segments, key=lambda s: s.start_time)])


@router.get("/meetings/{meeting_id}/transcript", response_model=TranscriptOut)
def get_transcript(meeting_id: str, version: str = "latest", db: Session = Depends(get_db)):
    """version: latest | working | original | corrected | approved | <number>."""
    get_meeting(db, meeting_id)
    return _transcript(db, meeting_id, version)


@router.put("/meetings/{meeting_id}/transcript", response_model=TranscriptOut)
def correct_transcript(meeting_id: str, body: TranscriptCorrection, db: Session = Depends(get_db)):
    """Save corrections as a new 'corrected' version. The original ASR version is never modified."""
    get_meeting(db, meeting_id)
    version, _ = transcript_service.save_corrections(db, meeting_id, [e.model_dump() for e in body.edits], body.note)
    db.commit()
    return _transcript(db, meeting_id, str(version.version))


@router.post("/meetings/{meeting_id}/transcript/approve", response_model=TranscriptOut)
def approve_transcript(meeting_id: str, db: Session = Depends(get_db)):
    get_meeting(db, meeting_id)
    version = transcript_service.approve(db, meeting_id)
    db.commit()
    return _transcript(db, meeting_id, str(version.version))


@router.get("/meetings/{meeting_id}/speakers", response_model=list[SpeakerOut])
def get_speakers(meeting_id: str, db: Session = Depends(get_db)):
    get_meeting(db, meeting_id)
    return list(db.scalars(select(Speaker).where(Speaker.meeting_id == meeting_id).order_by(Speaker.speaker_id)))


@router.put("/meetings/{meeting_id}/speakers", response_model=list[SpeakerOut])
def map_speakers(meeting_id: str, body: list[SpeakerMappingIn], db: Session = Depends(get_db)):
    """Map SPEAKER_01 -> a real person. Identity stays unconfirmed until `confirmed` is true."""
    speakers = transcript_service.update_speakers(db, meeting_id, [m.model_dump() for m in body])
    db.commit()
    return speakers
