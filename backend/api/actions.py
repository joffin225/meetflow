from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.api.meetings import get_meeting
from backend.api.projects import get_project
from backend.core.errors import Conflict, NotFound, ValidationFailed
from backend.repositories import tasks as task_repo
from backend.repositories import transcripts as trepo
from backend.schemas.api import (ActionCreate, ActionDecision, ActionOut, ActionUpdate, HistoryOut, MergeRequest,
                                 TaskStatusUpdate)
from backend.services import action_service, pipeline_service, project_memory_service
from backend.services.evidence_service import UNASSIGNED
from database.connection import get_db
from database.models import ActionItem, Meeting, TaskHistory

router = APIRouter(tags=["actions"])

OWNER_FLAGS = {"missing_owner", "owner_not_supported_by_transcript", "collective_owner", "speaker_identity_unconfirmed"}
DEADLINE_FLAGS = {"missing_deadline", "ambiguous_deadline", "deadline_not_in_transcript"}


def get_action(db: Session, action_id: str) -> ActionItem:
    a = db.get(ActionItem, action_id)
    if not a:
        raise NotFound(f"Action item {action_id} not found", code="action_not_found")
    return a


def _refresh_meeting_status(db: Session, meeting_id: str) -> None:
    pending = db.scalars(select(ActionItem.id).where(ActionItem.meeting_id == meeting_id,
                                                     ActionItem.status == "pending_approval")).first()
    m = db.get(Meeting, meeting_id)
    if m and not pending and m.status == "awaiting_action_approval":
        m.status = "completed"


@router.get("/meetings/{meeting_id}/actions", response_model=list[ActionOut])
def list_actions(meeting_id: str, status: str | None = None, db: Session = Depends(get_db)):
    get_meeting(db, meeting_id)
    q = select(ActionItem).where(ActionItem.meeting_id == meeting_id).order_by(ActionItem.created_at)
    if status:
        q = q.where(ActionItem.status == status)
    return list(db.scalars(q))


@router.post("/meetings/{meeting_id}/extract-actions", status_code=202)
def extract_actions(meeting_id: str, db: Session = Depends(get_db)):
    m = get_meeting(db, meeting_id)
    if not trepo.has_transcript(db, meeting_id):
        raise ValidationFailed("Transcribe the meeting first", code="no_transcript")
    job = pipeline_service.start_meeting_job(db, m, "actions", force=True)
    db.commit()
    pipeline_service.submit(job.id)
    return {"job_id": job.id, "meeting_id": meeting_id}


@router.post("/meetings/{meeting_id}/actions", response_model=ActionOut, status_code=201)
def add_action(meeting_id: str, body: ActionCreate, db: Session = Depends(get_db)):
    m = get_meeting(db, meeting_id)
    seg_map = {}
    if trepo.has_transcript(db, meeting_id):
        seg_map = {s["segment_id"]: s for s in trepo.segment_dicts(trepo.get_version(db, meeting_id, "working"))}
    item = action_service.create_manual(db, meeting_id, m.project_id, body.model_dump(), seg_map)
    db.commit()
    return item


@router.get("/actions/{action_id}", response_model=ActionOut)
def action_detail(action_id: str, db: Session = Depends(get_db)):
    return get_action(db, action_id)


@router.put("/actions/{action_id}", response_model=ActionOut)
def edit_action(action_id: str, body: ActionUpdate, db: Session = Depends(get_db)):
    a = get_action(db, action_id)
    data = body.model_dump(exclude_unset=True)
    changes: dict = {}
    flags = set(a.flags or [])
    if "description" in data and data["description"]:
        changes["description"] = data["description"].strip()
    if "owner_name" in data:
        owner = (data["owner_name"] or "").strip() or UNASSIGNED
        changes.update(owner_name=owner, owner_status="unassigned" if owner == UNASSIGNED else "confirmed",
                       owner_speaker_id=None if owner != a.owner_name else a.owner_speaker_id)
        flags -= OWNER_FLAGS
        if owner == UNASSIGNED:
            flags.add("missing_owner")
    if data.get("clear_deadline"):
        changes.update(deadline_date=None, deadline_status="none")
        flags = (flags - DEADLINE_FLAGS) | {"missing_deadline"}
    elif data.get("deadline_date"):
        changes.update(deadline_date=data["deadline_date"], deadline_status="confirmed")
        flags -= DEADLINE_FLAGS
    if data.get("priority"):
        changes["priority"] = data["priority"]
    if "dependencies" in data and data["dependencies"] is not None:
        deps = list(dict.fromkeys(d for d in data["dependencies"] if d != a.id))
        known = set(db.scalars(select(ActionItem.id).where(ActionItem.project_id == a.project_id, ActionItem.id.in_(deps))))
        unknown = set(deps) - known
        if unknown:
            raise ValidationFailed(f"Unknown task ids: {', '.join(sorted(unknown))}")
        changes["dependencies"] = deps
    task_repo.apply_changes(db, a, changes, changed_by="user", meeting_id=a.meeting_id, reason=data.get("reason"))
    a.flags = sorted(flags)
    db.commit()
    return a


def _decide(db: Session, action_id: str, status: str, body: ActionDecision) -> ActionItem:
    a = get_action(db, action_id)
    if a.status == "merged":
        raise Conflict("This item was merged into another task")
    task_repo.apply_changes(db, a, {"status": status}, changed_by=body.approved_by, meeting_id=a.meeting_id,
                            reason=body.reason, human=False)
    _refresh_meeting_status(db, a.meeting_id)
    db.commit()
    return a


@router.post("/actions/{action_id}/approve", response_model=ActionOut)
def approve_action(action_id: str, body: ActionDecision | None = None, db: Session = Depends(get_db)):
    return _decide(db, action_id, "approved", body or ActionDecision())


@router.post("/actions/{action_id}/reject", response_model=ActionOut)
def reject_action(action_id: str, body: ActionDecision | None = None, db: Session = Depends(get_db)):
    return _decide(db, action_id, "rejected", body or ActionDecision())


@router.post("/actions/merge", response_model=ActionOut)
def merge_actions(body: MergeRequest, db: Session = Depends(get_db)):
    """Merge duplicates, or apply a later meeting's update (new deadline/owner) to an existing task with full audit history."""
    target = project_memory_service.merge_into(db, body.source_ids, body.target_id, apply_changes=body.apply_changes,
                                               reason=body.reason)
    for sid in body.source_ids:
        src = db.get(ActionItem, sid)
        if src:
            _refresh_meeting_status(db, src.meeting_id)
    db.commit()
    return target


@router.get("/actions/{action_id}/history", response_model=list[HistoryOut])
def action_history(action_id: str, db: Session = Depends(get_db)):
    get_action(db, action_id)
    return list(db.scalars(select(TaskHistory).where(TaskHistory.task_id == action_id).order_by(TaskHistory.changed_at)))


@router.get("/actions/{action_id}/evidence")
def action_evidence(action_id: str, db: Session = Depends(get_db)):
    """Transcript segments that support this task, including evidence linked from later meetings."""
    a = get_action(db, action_id)

    def segments_for(meeting_id: str, ids: list[str]) -> list[dict]:
        if not ids or not trepo.has_transcript(db, meeting_id):
            return []
        names, _ = trepo.speaker_names(db, meeting_id)
        segs = {s["segment_id"]: s for s in trepo.segment_dicts(trepo.get_version(db, meeting_id, "working"))}
        return [{**segs[i], "speaker_name": names.get(segs[i]["speaker_id"]), "meeting_id": meeting_id}
                for i in ids if i in segs]

    ev = a.evidence or {}
    out = segments_for(a.meeting_id, ev.get("segment_ids", []))
    for link in ev.get("linked_evidence", []):
        out += segments_for(link.get("meeting_id"), link.get("segment_ids", []))
    return {"task_id": a.id, "quote": ev.get("quote"), "segments": out}


@router.get("/projects/{project_id}/tasks", response_model=list[ActionOut])
def project_tasks(project_id: str, status: str | None = None, db: Session = Depends(get_db)):
    get_project(db, project_id)
    q = select(ActionItem).where(ActionItem.project_id == project_id).order_by(ActionItem.created_at)
    if status:
        q = q.where(ActionItem.status == status)
    return list(db.scalars(q))


@router.put("/tasks/{task_id}/status", response_model=ActionOut)
def update_task_status(task_id: str, body: TaskStatusUpdate, db: Session = Depends(get_db)):
    a = get_action(db, task_id)
    if a.status != "approved":
        raise Conflict("Only approved tasks are tracked on the execution board. Approve it first.")
    task_repo.apply_changes(db, a, {"execution_status": body.execution_status}, changed_by="user",
                            reason=body.reason, human=False)
    db.commit()
    return a
