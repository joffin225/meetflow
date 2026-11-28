from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.api.projects import get_project
from backend.core.config import get_settings
from backend.core.errors import Forbidden, NotFound, ValidationFailed
from backend.repositories import jobs as jobs_repo
from backend.schemas.api import (DecisionUpdate, JobOut, MeetingOut, MeetingStatus, MinutesOut, MinutesUpdate,
                                 ProcessRequest)
from backend.services import export_service, media_service, pipeline_service
from database.connection import get_db
from database.models import Meeting, MeetingDecision, MeetingSummary, ProcessingJob

router = APIRouter(tags=["meetings"])


def get_meeting(db: Session, meeting_id: str) -> Meeting:
    m = db.get(Meeting, meeting_id)
    if not m:
        raise NotFound(f"Meeting {meeting_id} not found", code="meeting_not_found")
    return m


def _opt_int(v: str | int | None) -> int | None:
    if v in (None, "", "0", 0):
        return None
    return int(v)


def create_meeting_record(db: Session, *, project_id: str, filename: str, title: str | None, kind: str,
                          meeting_date: date | None, language: str | None, min_speakers: int | None,
                          max_speakers: int | None) -> Meeting:
    ext = media_service.check_extension(filename)
    if min_speakers and max_speakers and min_speakers > max_speakers:
        raise ValidationFailed("min_speakers cannot be larger than max_speakers")
    m = Meeting(project_id=project_id, title=(title or Path(filename).stem)[:255], kind=kind,
                meeting_date=meeting_date or date.today(), original_filename=filename, media_format=ext,
                media_type="video" if ext in media_service.VIDEO_EXTENSIONS else "audio",
                language=(language or None) if language not in ("auto", "") else None,
                min_speakers=min_speakers, max_speakers=max_speakers)
    db.add(m)
    db.flush()
    return m


def finalize_upload(db: Session, m: Meeting, path: Path, size: int, auto_process: bool, auto_continue: bool,
                    pipeline: str | None = None) -> dict:
    m.media_path, m.size_bytes = str(path), size
    try:
        info = media_service.media_info(path)  # fail fast on corrupt files, and show duration immediately
        m.duration_s = info["duration_s"]
        m.media_type = "video" if info["has_video"] else "audio"
    except Exception:
        media_service.delete_meeting_files(m.id)
        db.rollback()
        raise
    job = None
    if auto_process:
        job = pipeline_service.start_meeting_job(db, m, pipeline or ("full" if auto_continue else "transcribe"),
                                                 auto_continue=auto_continue)
    db.commit()
    if job:
        pipeline_service.submit(job.id)
    db.refresh(m)
    return {"meeting": MeetingOut.model_validate(m).model_dump(mode="json"), "job_id": job.id if job else None}


@router.post("/meetings/upload", status_code=201)
def upload_meeting(file: UploadFile = File(...), project_id: str = Form(...), title: str | None = Form(None),
                   meeting_date: date | None = Form(None), language: str | None = Form(None),
                   min_speakers: str | None = Form(None), max_speakers: str | None = Form(None),
                   auto_process: bool = Form(True), auto_continue: bool = Form(False), db: Session = Depends(get_db)):
    project = get_project(db, project_id)
    m = create_meeting_record(db, project_id=project.id, filename=file.filename or "upload", title=title,
                              kind="meeting", meeting_date=meeting_date, language=language,
                              min_speakers=_opt_int(min_speakers), max_speakers=_opt_int(max_speakers))
    path, size = media_service.save_upload(file.file, file.filename or "upload", m.id)
    return finalize_upload(db, m, path, size, auto_process, auto_continue)


class PathImport(BaseModel):
    path: str
    project_id: str
    title: str | None = None
    meeting_date: date | None = None
    language: str | None = None
    min_speakers: int | None = None
    max_speakers: int | None = None
    kind: str = "meeting"
    auto_process: bool = True
    auto_continue: bool = False


@router.post("/meetings/import-path", status_code=201)
def import_from_path(body: PathImport, db: Session = Depends(get_db)):
    """Import a large local file without uploading it through the browser (disabled unless MI_ALLOW_PATH_IMPORT)."""
    if not get_settings().app.allow_path_import:
        raise Forbidden("Importing by server path is disabled (set MI_ALLOW_PATH_IMPORT=true for local use)")
    src = Path(body.path).expanduser()
    if not src.is_file():
        raise ValidationFailed(f"File not found: {src}")
    project_id = body.project_id
    if body.kind == "audio":
        from backend.api.projects import system_project

        project_id = system_project(db).id
    else:
        get_project(db, project_id)
    m = create_meeting_record(db, project_id=project_id, filename=src.name, title=body.title, kind=body.kind,
                              meeting_date=body.meeting_date, language=body.language,
                              min_speakers=body.min_speakers, max_speakers=body.max_speakers)
    path, size = media_service.copy_local_file(src, m.id)
    return finalize_upload(db, m, path, size, body.auto_process, body.auto_continue,
                           pipeline="audio" if body.kind == "audio" else None)


@router.get("/meetings", response_model=list[MeetingOut])
def list_meetings(project_id: str | None = None, kind: str | None = None, db: Session = Depends(get_db)):
    q = select(Meeting).order_by(Meeting.meeting_date.desc(), Meeting.created_at.desc())
    if project_id:
        q = q.where(Meeting.project_id == project_id)
    if kind:
        q = q.where(Meeting.kind == kind)
    return list(db.scalars(q))


@router.get("/meetings/{meeting_id}", response_model=MeetingOut)
def meeting_detail(meeting_id: str, db: Session = Depends(get_db)):
    return get_meeting(db, meeting_id)


class MeetingPatch(BaseModel):
    title: str | None = None
    meeting_date: date | None = None
    language: str | None = None
    min_speakers: int | None = None
    max_speakers: int | None = None


@router.patch("/meetings/{meeting_id}", response_model=MeetingOut)
def update_meeting(meeting_id: str, body: MeetingPatch, db: Session = Depends(get_db)):
    m = get_meeting(db, meeting_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(m, k, v)
    db.commit()
    return m


@router.delete("/meetings/{meeting_id}", status_code=204)
def delete_meeting(meeting_id: str, media_only: bool = False, db: Session = Depends(get_db)):
    """Delete the recording (media_only=true keeps transcripts) or the meeting and all derived data."""
    m = get_meeting(db, meeting_id)
    media_service.delete_meeting_files(m.id, media_only=media_only)
    if media_only:
        m.media_deleted, m.media_path, m.audio_path, m.preview_path = True, None, None, None
    else:
        from database.models import ActionItem

        for t in db.scalars(select(ActionItem).where(ActionItem.meeting_id == meeting_id)):
            db.delete(t)
        db.delete(m)
    db.commit()


@router.post("/meetings/{meeting_id}/process", status_code=202)
def process_meeting(meeting_id: str, body: ProcessRequest | None = None, db: Session = Depends(get_db)):
    body = body or ProcessRequest()
    m = get_meeting(db, meeting_id)
    if m.media_deleted:
        raise ValidationFailed("The original recording was deleted; it cannot be processed again")
    pipeline = "audio" if m.kind == "audio" else ("full" if body.auto_continue else "transcribe")
    job = pipeline_service.start_meeting_job(db, m, pipeline, force=body.force, auto_continue=body.auto_continue)
    db.commit()
    pipeline_service.submit(job.id)
    return {"job_id": job.id, "meeting_id": m.id}


@router.get("/meetings/{meeting_id}/status", response_model=MeetingStatus)
def meeting_status(meeting_id: str, db: Session = Depends(get_db)):
    m = get_meeting(db, meeting_id)
    job = jobs_repo.latest_for_meeting(db, meeting_id)
    return MeetingStatus(meeting=MeetingOut.model_validate(m), latest_job=JobOut.model_validate(job) if job else None)


@router.get("/meetings/{meeting_id}/media")
def meeting_media(meeting_id: str, db: Session = Depends(get_db)):
    m = get_meeting(db, meeting_id)
    path = m.preview_path or m.audio_path
    if not path or not Path(path).exists():
        raise NotFound("No playable audio for this meeting yet")
    return FileResponse(path, media_type="audio/mpeg" if path.endswith(".mp3") else "audio/wav")


# ---------------------------------------------------------------- minutes & decisions
def _decision_dict(d: MeetingDecision) -> dict:
    return {"id": d.id, "description": d.description, "category": d.category, "status": d.status,
            "decided_by": d.decided_by, "evidence": d.evidence, "flags": d.flags, "created_by": d.created_by,
            "is_human_edited": d.is_human_edited}


@router.get("/meetings/{meeting_id}/minutes", response_model=MinutesOut)
def get_minutes(meeting_id: str, version: int | None = None, db: Session = Depends(get_db)):
    get_meeting(db, meeting_id)
    q = select(MeetingSummary).where(MeetingSummary.meeting_id == meeting_id)
    versions = [v for v in db.scalars(select(MeetingSummary.version).where(MeetingSummary.meeting_id == meeting_id)
                                      .order_by(MeetingSummary.version))]
    s = db.scalars(q.where(MeetingSummary.version == version) if version else q.order_by(MeetingSummary.version.desc())).first()
    if not s:
        raise NotFound("No minutes generated yet", code="minutes_not_found")
    decisions = db.scalars(select(MeetingDecision).where(MeetingDecision.meeting_id == meeting_id)
                           .order_by(MeetingDecision.created_at))
    return MinutesOut(meeting_id=meeting_id, version=s.version, created_by=s.created_by, approved=s.approved,
                      content=s.content, decisions=[_decision_dict(d) for d in decisions], versions=versions)


@router.put("/meetings/{meeting_id}/minutes", response_model=MinutesOut)
def edit_minutes(meeting_id: str, body: MinutesUpdate, db: Session = Depends(get_db)):
    """Human edits are saved as a new version; the AI version is kept."""
    get_meeting(db, meeting_id)
    latest = db.scalars(select(MeetingSummary).where(MeetingSummary.meeting_id == meeting_id)
                        .order_by(MeetingSummary.version.desc())).first()
    if not latest:
        raise NotFound("No minutes to edit yet")
    content = {**latest.content, **body.content}
    db.add(MeetingSummary(meeting_id=meeting_id, version=latest.version + 1, content=content, created_by="user",
                          transcript_version=latest.transcript_version))
    db.commit()
    return get_minutes(meeting_id, None, db)


@router.post("/meetings/{meeting_id}/minutes/approve", response_model=MinutesOut)
def approve_minutes(meeting_id: str, db: Session = Depends(get_db)):
    s = db.scalars(select(MeetingSummary).where(MeetingSummary.meeting_id == meeting_id)
                   .order_by(MeetingSummary.version.desc())).first()
    if not s:
        raise NotFound("No minutes to approve")
    s.approved = True
    db.commit()
    return get_minutes(meeting_id, None, db)


@router.post("/meetings/{meeting_id}/generate-minutes", status_code=202)
def generate_minutes(meeting_id: str, include_actions: bool = True, db: Session = Depends(get_db)):
    m = get_meeting(db, meeting_id)
    from backend.repositories.transcripts import has_transcript

    if not has_transcript(db, meeting_id):
        raise ValidationFailed("Transcribe the meeting first", code="no_transcript")
    job = pipeline_service.start_meeting_job(db, m, "intelligence" if include_actions else "minutes", force=True)
    db.commit()
    pipeline_service.submit(job.id)
    return {"job_id": job.id, "meeting_id": m.id}


@router.get("/meetings/{meeting_id}/decisions")
def list_decisions(meeting_id: str, db: Session = Depends(get_db)):
    get_meeting(db, meeting_id)
    return [_decision_dict(d) for d in db.scalars(select(MeetingDecision).where(MeetingDecision.meeting_id == meeting_id))]


@router.put("/decisions/{decision_id}")
def update_decision(decision_id: str, body: DecisionUpdate, db: Session = Depends(get_db)):
    d = db.get(MeetingDecision, decision_id)
    if not d:
        raise NotFound(f"Decision {decision_id} not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(d, k, v)
    d.is_human_edited = True
    db.commit()
    return _decision_dict(d)


# ---------------------------------------------------------------- export
@router.get("/meetings/{meeting_id}/export")
def export_meeting(meeting_id: str, artifact: str = "minutes", format: str = "md", version: str = "working",
                   db: Session = Depends(get_db)):
    m = get_meeting(db, meeting_id)
    fmt = format.lower()
    if artifact == "transcript" and fmt in {"txt", "srt", "vtt", "json"}:
        data = export_service.transcript_text_format(db, meeting_id, fmt, version)
    else:
        builders = {"minutes": lambda: export_service.minutes_doc(db, meeting_id),
                    "actions": lambda: export_service.actions_doc(db, meeting_id=meeting_id),
                    "transcript": lambda: export_service.transcript_doc(db, meeting_id, version)}
        if artifact not in builders:
            raise ValidationFailed(f"Unknown artifact '{artifact}'")
        data = export_service.render(builders[artifact](), fmt)
    name = f"{media_service.safe_filename(m.title).replace(' ', '_')}_{artifact}.{fmt}"
    return Response(content=data, media_type=export_service.MEDIA_TYPES.get(fmt, "application/octet-stream"),
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------------------------------------------------------------- jobs
@router.get("/jobs", response_model=list[JobOut])
def list_jobs(meeting_id: str | None = None, project_id: str | None = None, limit: int = 20,
              db: Session = Depends(get_db)):
    q = select(ProcessingJob).order_by(ProcessingJob.created_at.desc()).limit(limit)
    if meeting_id:
        q = q.where(ProcessingJob.meeting_id == meeting_id)
    if project_id:
        q = q.where(ProcessingJob.project_id == project_id)
    return list(db.scalars(q))


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: str, db: Session = Depends(get_db)):
    job = db.get(ProcessingJob, job_id)
    if not job:
        raise NotFound(f"Job {job_id} not found")
    return job


@router.post("/jobs/{job_id}/retry", status_code=202)
def retry_job(job_id: str, db: Session = Depends(get_db)):
    job = pipeline_service.retry_job(db, job_id)
    if job.meeting_id:
        get_meeting(db, job.meeting_id).status = "queued"
    db.commit()
    pipeline_service.submit(job.id)
    return {"job_id": job.id, "retry_of": job_id}


@router.get("/stats")
def stats(db: Session = Depends(get_db)):
    from database.models import ActionItem, Project

    return {
        "projects": db.scalar(select(func.count()).select_from(Project).where(Project.is_system.is_(False))) or 0,
        "meetings": db.scalar(select(func.count()).select_from(Meeting).where(Meeting.kind == "meeting")) or 0,
        "audio_transcriptions": db.scalar(select(func.count()).select_from(Meeting).where(Meeting.kind == "audio")) or 0,
        "pending_approval": db.scalar(select(func.count()).select_from(ActionItem)
                                      .where(ActionItem.status == "pending_approval")) or 0,
        "open_tasks": db.scalar(select(func.count()).select_from(ActionItem)
                                .where(ActionItem.status == "approved", ActionItem.execution_status != "done")) or 0,
        "overdue_tasks": db.scalar(select(func.count()).select_from(ActionItem)
                                   .where(ActionItem.status == "approved", ActionItem.execution_status != "done",
                                          ActionItem.deadline_date < date.today())) or 0,
        "running_jobs": db.scalar(select(func.count()).select_from(ProcessingJob)
                                  .where(ProcessingJob.status.in_(["queued", "running"]))) or 0,
    }
