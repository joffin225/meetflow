"""Processing-job bookkeeping. Each update uses its own short session so the worker thread never holds a lock."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.connection import session_scope
from database.models import Meeting, ProcessingJob


def now() -> datetime:
    return datetime.now(timezone.utc)


def create(db: Session, job_type: str, *, meeting_id: str | None = None, project_id: str | None = None,
           params: dict | None = None, retry_of: str | None = None, stages: dict | None = None) -> ProcessingJob:
    job = ProcessingJob(job_type=job_type, meeting_id=meeting_id, project_id=project_id, params=params or {},
                        retry_of=retry_of, stages=stages or {})
    db.add(job)
    db.flush()
    return job


def update(job_id: str, **fields: Any) -> None:
    with session_scope() as db:
        job = db.get(ProcessingJob, job_id)
        if job:
            for k, v in fields.items():
                setattr(job, k, v)


def set_stage(job_id: str, stage: str, *, sync_meeting: bool = True, **info: Any) -> None:
    with session_scope() as db:
        job = db.get(ProcessingJob, job_id)
        if not job:
            return
        stages = dict(job.stages or {})
        stages[stage] = {**stages.get(stage, {}), **info}
        job.stages = stages
        if info.get("status") == "running":
            job.current_stage = stage
        if job.meeting_id and sync_meeting:
            meeting = db.get(Meeting, job.meeting_id)
            if meeting:
                ms = dict(meeting.stage_status or {})
                ms[stage] = {**ms.get(stage, {}), **info, "job_id": job_id}
                meeting.stage_status = ms


def latest_for_meeting(db: Session, meeting_id: str) -> ProcessingJob | None:
    return db.scalars(select(ProcessingJob).where(ProcessingJob.meeting_id == meeting_id)
                      .order_by(ProcessingJob.created_at.desc())).first()


def active_for_meeting(db: Session, meeting_id: str) -> ProcessingJob | None:
    return db.scalars(select(ProcessingJob).where(ProcessingJob.meeting_id == meeting_id,
                                                  ProcessingJob.status.in_(["queued", "running"]))).first()


def active_for_project(db: Session, project_id: str, job_type: str) -> ProcessingJob | None:
    return db.scalars(select(ProcessingJob).where(ProcessingJob.project_id == project_id,
                                                  ProcessingJob.job_type == job_type,
                                                  ProcessingJob.status.in_(["queued", "running"]))).first()
