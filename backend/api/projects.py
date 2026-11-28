from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.core.errors import Conflict, NotFound
from backend.schemas.api import ParticipantIn, ProjectCreate, ProjectDetail, ProjectOut
from backend.services.media_service import delete_meeting_files
from database.connection import get_db
from database.models import ActionItem, Meeting, Participant, Project, TaskHistory

router = APIRouter(tags=["projects"])
SYSTEM_PROJECT_NAME = "Standalone audio transcriptions"


def get_project(db: Session, project_id: str) -> Project:
    p = db.get(Project, project_id)
    if not p:
        raise NotFound(f"Project {project_id} not found", code="project_not_found")
    return p


def system_project(db: Session) -> Project:
    p = db.scalars(select(Project).where(Project.is_system.is_(True))).first()
    if not p:
        p = Project(name=SYSTEM_PROJECT_NAME, description="Diarized transcripts of any audio (not meeting analysis)",
                    is_system=True)
        db.add(p)
        db.flush()
    return p


@router.post("/projects", response_model=ProjectOut, status_code=201)
def create_project(body: ProjectCreate, db: Session = Depends(get_db)):
    if db.scalars(select(Project).where(func.lower(Project.name) == body.name.strip().lower())).first():
        raise Conflict(f"A project named '{body.name}' already exists")
    p = Project(name=body.name.strip(), description=body.description)
    db.add(p)
    db.commit()
    return p


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(include_system: bool = False, db: Session = Depends(get_db)):
    q = select(Project).order_by(Project.created_at.desc())
    if not include_system:
        q = q.where(Project.is_system.is_(False))
    return list(db.scalars(q))


@router.get("/projects/{project_id}", response_model=ProjectDetail)
def project_detail(project_id: str, db: Session = Depends(get_db)):
    p = get_project(db, project_id)
    counts = dict(db.execute(select(ActionItem.status, func.count()).where(ActionItem.project_id == project_id)
                             .group_by(ActionItem.status)).all())
    meeting_count = db.scalar(select(func.count()).select_from(Meeting).where(Meeting.project_id == project_id))
    participants = [{"id": x.id, "name": x.name, "role": x.role} for x in p.participants]
    return ProjectDetail(**ProjectOut.model_validate(p).model_dump(), meeting_count=meeting_count or 0,
                         task_counts=counts, participants=participants)


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: str, db: Session = Depends(get_db)):
    p = get_project(db, project_id)
    for m in p.meetings:
        delete_meeting_files(m.id)
    for t in db.scalars(select(ActionItem).where(ActionItem.project_id == project_id)):
        db.delete(t)
    db.delete(p)
    db.commit()


@router.post("/projects/{project_id}/participants", status_code=201)
def add_participant(project_id: str, body: ParticipantIn, db: Session = Depends(get_db)):
    get_project(db, project_id)
    if db.scalars(select(Participant).where(Participant.project_id == project_id, Participant.name == body.name)).first():
        raise Conflict(f"{body.name} is already a participant")
    x = Participant(project_id=project_id, name=body.name.strip(), role=body.role)
    db.add(x)
    db.commit()
    return {"id": x.id, "name": x.name, "role": x.role}


@router.delete("/projects/{project_id}/participants/{participant_id}", status_code=204)
def remove_participant(project_id: str, participant_id: int, db: Session = Depends(get_db)):
    x = db.get(Participant, participant_id)
    if not x or x.project_id != project_id:
        raise NotFound("Participant not found")
    db.delete(x)
    db.commit()


@router.get("/projects/{project_id}/progress")
def project_progress(project_id: str, db: Session = Depends(get_db)):
    get_project(db, project_id)
    today = date.today()
    tasks = list(db.scalars(select(ActionItem).where(ActionItem.project_id == project_id)))
    approved = [t for t in tasks if t.status == "approved"]
    by_status = {s: sum(1 for t in approved if t.execution_status == s) for s in ("todo", "in_progress", "blocked", "done")}
    overdue = [t for t in approved if t.deadline_date and t.deadline_date < today and t.execution_status != "done"]
    upcoming = [t for t in approved if t.deadline_date and today <= t.deadline_date <= today + timedelta(days=7)
                and t.execution_status != "done"]
    owners: dict[str, dict] = {}
    for t in approved:
        o = owners.setdefault(t.owner_name, {"open": 0, "done": 0, "overdue": 0})
        o["done" if t.execution_status == "done" else "open"] += 1
        if t in overdue:
            o["overdue"] += 1
    ids = [t.id for t in tasks]
    changes = []
    if ids:
        rows = db.scalars(select(TaskHistory).where(TaskHistory.task_id.in_(ids),
                                                    TaskHistory.field.in_(["deadline_date", "owner_name", "status",
                                                                           "execution_status", "description"]))
                          .order_by(TaskHistory.changed_at.desc()).limit(50))
        changes = [{"task_id": h.task_id, "field": h.field, "old": h.old_value, "new": h.new_value,
                    "changed_by": h.changed_by, "meeting_id": h.meeting_id, "reason": h.reason,
                    "changed_at": h.changed_at.isoformat()} for h in rows]
    brief = lambda t: {"task_id": t.id, "description": t.description, "owner": t.owner_name,  # noqa: E731
                       "deadline": t.deadline_date.isoformat() if t.deadline_date else None,
                       "execution_status": t.execution_status}
    return {
        "project_id": project_id,
        "meetings": db.scalar(select(func.count()).select_from(Meeting).where(Meeting.project_id == project_id)) or 0,
        "total_tasks": len(tasks),
        "pending_approval": sum(1 for t in tasks if t.status == "pending_approval"),
        "approved_tasks": len(approved),
        "by_execution_status": by_status,
        "completion_pct": round(100 * by_status["done"] / len(approved), 1) if approved else 0.0,
        "overdue": [brief(t) for t in overdue],
        "upcoming_7_days": [brief(t) for t in upcoming],
        "by_owner": owners,
        "recent_changes": changes,
    }
