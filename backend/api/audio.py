"""Extra feature: turn ANY audio/video (interview, podcast, lecture, call...) into a diarized transcript.

Runs only the speech stages (no minutes/actions). Results live in a hidden system project and reuse the
transcript, speaker-mapping, correction and export endpoints of /meetings/{id}.
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.api.meetings import _opt_int, create_meeting_record, finalize_upload
from backend.api.projects import system_project
from backend.schemas.api import MeetingOut
from backend.services import media_service
from database.connection import get_db
from database.models import Meeting

router = APIRouter(tags=["diarized transcripts"])


@router.post("/audio/transcribe", status_code=201)
def transcribe_any_audio(file: UploadFile = File(...), title: str | None = Form(None),
                         language: str | None = Form(None), min_speakers: str | None = Form(None),
                         max_speakers: str | None = Form(None), recorded_on: date | None = Form(None),
                         db: Session = Depends(get_db)):
    project = system_project(db)
    m = create_meeting_record(db, project_id=project.id, filename=file.filename or "audio", title=title, kind="audio",
                              meeting_date=recorded_on, language=language, min_speakers=_opt_int(min_speakers),
                              max_speakers=_opt_int(max_speakers))
    path, size = media_service.save_upload(file.file, file.filename or "audio", m.id)
    return finalize_upload(db, m, path, size, auto_process=True, auto_continue=False, pipeline="audio")


@router.get("/audio", response_model=list[MeetingOut])
def list_audio_transcriptions(db: Session = Depends(get_db)):
    return list(db.scalars(select(Meeting).where(Meeting.kind == "audio").order_by(Meeting.created_at.desc())))
