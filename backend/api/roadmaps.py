from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.api.projects import get_project
from backend.core.errors import NotFound, ValidationFailed
from backend.schemas.api import RoadmapEdit, RoadmapGenerate, RoadmapOut
from backend.services import export_service, pipeline_service, roadmap_service
from backend.services.media_service import safe_filename
from database.connection import get_db
from database.models import Roadmap

router = APIRouter(tags=["roadmaps"])


def get_roadmap(db: Session, roadmap_id: str) -> Roadmap:
    r = db.get(Roadmap, roadmap_id)
    if not r:
        raise NotFound(f"Roadmap {roadmap_id} not found", code="roadmap_not_found")
    return r


@router.post("/roadmaps/generate", status_code=202)
def generate_roadmap(body: RoadmapGenerate, db: Session = Depends(get_db)):
    get_project(db, body.project_id)
    if not roadmap_service.approved_tasks(db, body.project_id):
        raise ValidationFailed("No approved tasks in this project yet. Approve action items first.",
                               code="no_approved_tasks")
    job = pipeline_service.start_roadmap_job(db, body.project_id)
    db.commit()
    pipeline_service.submit(job.id)
    return {"job_id": job.id, "project_id": body.project_id}


@router.get("/projects/{project_id}/roadmap", response_model=RoadmapOut)
def project_roadmap(project_id: str, db: Session = Depends(get_db)):
    get_project(db, project_id)
    r = roadmap_service.latest(db, project_id)
    if not r:
        raise NotFound("No roadmap generated yet", code="roadmap_not_found")
    return r


@router.get("/projects/{project_id}/roadmaps")
def roadmap_versions(project_id: str, db: Session = Depends(get_db)):
    rows = db.scalars(select(Roadmap).where(Roadmap.project_id == project_id).order_by(Roadmap.version.desc()))
    return [{"id": r.id, "version": r.version, "created_by": r.created_by, "validation_status": r.validation_status,
             "created_at": r.created_at.isoformat(), "errors": r.validation.get("error_count", 0)} for r in rows]


@router.get("/roadmaps/{roadmap_id}", response_model=RoadmapOut)
def roadmap_detail(roadmap_id: str, db: Session = Depends(get_db)):
    return get_roadmap(db, roadmap_id)


@router.put("/roadmaps/{roadmap_id}", response_model=RoadmapOut)
def edit_roadmap(roadmap_id: str, body: RoadmapEdit, db: Session = Depends(get_db)):
    """Edit workstreams / inferred dependencies / milestones. Saved as a new, re-validated version."""
    r = roadmap_service.edit(db, roadmap_id, body.model_dump(exclude_none=True))
    db.commit()
    return r


@router.post("/roadmaps/{roadmap_id}/validate", response_model=RoadmapOut)
def revalidate(roadmap_id: str, db: Session = Depends(get_db)):
    """Re-run validation against the current approved tasks (e.g. after approving more tasks or changing deadlines)."""
    r = roadmap_service.edit(db, roadmap_id, {})
    db.commit()
    return r


@router.post("/roadmaps/{roadmap_id}/approve", response_model=RoadmapOut)
def approve_roadmap(roadmap_id: str, db: Session = Depends(get_db)):
    r = get_roadmap(db, roadmap_id)
    r.validation_status = "approved"
    r.approved_at = datetime.now(timezone.utc)
    r.content = {**r.content, "validation_status": "approved"}
    db.commit()
    return r


@router.get("/projects/{project_id}/export")
def export_project(project_id: str, artifact: str = "roadmap", format: str = "md", db: Session = Depends(get_db)):
    p = get_project(db, project_id)
    if artifact == "roadmap":
        doc = export_service.roadmap_doc(db, project_id)
    elif artifact == "tasks":
        doc = export_service.actions_doc(db, project_id=project_id)
    else:
        raise ValidationFailed(f"Unknown artifact '{artifact}'")
    data = export_service.render(doc, format.lower())
    name = f"{safe_filename(p.name).replace(' ', '_')}_{artifact}.{format.lower()}"
    return Response(content=data, media_type=export_service.MEDIA_TYPES.get(format.lower(), "application/octet-stream"),
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
