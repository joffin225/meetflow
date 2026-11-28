"""Execution roadmap: LLM grouping + inferred dependencies, then deterministic assembly and DAG validation.

Three categories are kept separate everywhere (spec 6.4):
  1. confirmed commitments  -> approved tasks with their meeting-stated (explicit) dependencies
  2. AI-inferred dependencies -> kind = "inferred"
  3. AI-recommended tasks / milestones -> never shown as meeting decisions
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.core.config import get_settings
from backend.core.errors import NotFound, ValidationFailed
from backend.schemas.llm_outputs import LLMRoadmap
from backend.services.dependency_service import Dep, TaskNode, validate_plan
from backend.services.llm_service import run_structured
from database.connection import session_scope
from database.models import ActionItem, Project, Roadmap, TaskDependency, Workstream

UNSORTED = "Unsorted"


def raw_path(project_id: str, job_id: str) -> Path:
    p = get_settings().storage_path / "transcripts" / "_roadmaps" / project_id
    p.mkdir(parents=True, exist_ok=True)
    return p / f"{job_id}.json"


def approved_tasks(db: Session, project_id: str) -> list[ActionItem]:
    return list(db.scalars(select(ActionItem).where(ActionItem.project_id == project_id,
                                                    ActionItem.status == "approved")
                           .order_by(ActionItem.created_at)))


def generate(project_id: str, job_id: str, progress=None) -> None:
    """Stage `roadmap_generation`: call the LLM and checkpoint its raw output."""
    with session_scope() as db:
        project = db.get(Project, project_id)
        if not project:
            raise NotFound(f"Project {project_id} not found")
        tasks = approved_tasks(db, project_id)
        if not tasks:
            raise ValidationFailed("No approved tasks in this project yet. Approve action items first.",
                                   code="no_approved_tasks")
        task_payload = [{"task_id": t.id, "description": t.description, "owner": t.owner_name,
                         "deadline": t.deadline_date.isoformat() if t.deadline_date else None,
                         "priority": t.priority, "status": t.execution_status} for t in tasks]
        explicit = [{"task_id": t.id, "depends_on": d} for t in tasks for d in (t.dependencies or [])]
        project_name = project.name
    if progress:
        progress(0.1, f"Planning {len(task_payload)} approved tasks")
    out, run_id = run_structured(
        stage="roadmap_generation", prompt_name="roadmap_generation", schema=LLMRoadmap, project_id=project_id,
        variables={"project_name": project_name, "today": date.today().isoformat(),
                   "tasks": json.dumps(task_payload, ensure_ascii=False, indent=1),
                   "explicit_dependencies": json.dumps(explicit)})
    raw_path(project_id, job_id).write_text(json.dumps({"model_run_id": run_id, "output": out.model_dump()}))


def validate_and_store(project_id: str, job_id: str, progress=None) -> str:
    """Stage `dependency_validation`: assemble, validate with NetworkX and save a new roadmap version."""
    data = json.loads(raw_path(project_id, job_id).read_text())
    out = data["output"]
    with session_scope() as db:
        roadmap = assemble(db, project_id, workstreams=out["workstreams"],
                           inferred=[{**d, "kind": "inferred"} for d in out["inferred_dependencies"]],
                           milestones=out["milestones"], recommended=out["recommended_tasks"],
                           missing_prerequisites=out["missing_prerequisites"], created_by="ai",
                           model_run_id=data.get("model_run_id"))
        return roadmap.id


def assemble(db: Session, project_id: str, *, workstreams: list[dict], inferred: list[dict], milestones: list[dict],
             recommended: list[dict], missing_prerequisites: list[str], created_by: str,
             model_run_id: str | None = None) -> Roadmap:
    settings = get_settings()
    tasks = {t.id: t for t in approved_tasks(db, project_id)}
    all_ids = set(db.scalars(select(ActionItem.id).where(ActionItem.project_id == project_id)))

    # workstreams: each approved task in exactly one workstream
    placed: set[str] = set()
    ws_list: list[dict] = []
    for ws in workstreams:
        ids = [t for t in dict.fromkeys(ws.get("task_ids", [])) if t in tasks and t not in placed]
        placed.update(ids)
        if ids:
            ws_list.append({"name": ws.get("name") or "Workstream", "description": ws.get("description"), "task_ids": ids})
    leftovers = [t for t in tasks if t not in placed]
    if leftovers:
        ws_list.append({"name": UNSORTED, "description": "Tasks not yet assigned to a workstream", "task_ids": leftovers})

    explicit = [Dep(task_id=t.id, depends_on=d, kind="explicit", rationale="Stated in meeting")
                for t in tasks.values() for d in (t.dependencies or [])]
    explicit_pairs = {(d.task_id, d.depends_on) for d in explicit}
    inferred_deps = [Dep(task_id=d["task_id"], depends_on=d["depends_on"], kind=d.get("kind", "inferred"),
                         rationale=d.get("rationale"))
                     for d in inferred if (d["task_id"], d["depends_on"]) not in explicit_pairs]

    nodes = {tid: TaskNode(task_id=tid, description=t.description, owner=t.owner_name, deadline=t.deadline_date,
                           status=t.execution_status, created=t.created_at.date() if t.created_at else None)
             for tid, t in tasks.items()}
    report = validate_plan(nodes, explicit + inferred_deps, today=date.today(),
                           known_unapproved=all_ids - set(tasks), overload_threshold=settings.app.overload_threshold)
    for note in missing_prerequisites:
        report.add("missing_prerequisite", "warning", f"AI note: {note}")

    milestone_tasks = {m["task_id"]: m for m in milestones if m.get("task_id") in tasks}
    deps_by_task: dict[str, list[dict]] = {}
    for d in report.valid_dependencies:
        deps_by_task.setdefault(d.task_id, []).append({"task_id": d.depends_on, "kind": d.kind})

    version = (db.scalar(select(func.max(Roadmap.version)).where(Roadmap.project_id == project_id)) or 0) + 1
    roadmap = Roadmap(project_id=project_id, version=version, created_by=created_by, model_run_id=model_run_id,
                      validation=report.to_dict(), validation_status="pending_review")
    db.add(roadmap)
    db.flush()

    content_ws = []
    for pos, ws in enumerate(ws_list):
        w = Workstream(roadmap_id=roadmap.id, name=ws["name"], description=ws.get("description"), position=pos,
                       task_ids=ws["task_ids"])
        db.add(w)
        db.flush()
        rows = []
        for tid in sorted(ws["task_ids"], key=lambda x: (report.sequence.get(x, 999), x)):
            t, sched = tasks[tid], report.schedule.get(tid, {})
            rows.append({
                "task_id": tid, "description": t.description, "sequence": report.sequence.get(tid),
                "owner": t.owner_name, "owner_status": t.owner_status, "priority": t.priority,
                "start_date": sched.get("start_date"), "end_date": sched.get("end_date"),
                "deadline": t.deadline_date.isoformat() if t.deadline_date else None,
                "deadline_status": t.deadline_status, "schedule_estimated": sched.get("schedule_estimated", True),
                "dependencies": deps_by_task.get(tid, []), "milestone": tid in milestone_tasks,
                "execution_status": t.execution_status, "source_meeting_id": t.meeting_id,
            })
        content_ws.append({"workstream_id": w.id, "name": w.name, "description": w.description, "tasks": rows})

    for d in report.valid_dependencies:
        db.add(TaskDependency(roadmap_id=roadmap.id, task_id=d.task_id, depends_on_task_id=d.depends_on,
                              kind=d.kind, rationale=d.rationale))

    roadmap.content = {
        "roadmap_id": roadmap.id, "project_id": project_id, "version": version,
        "workstreams": content_ws,
        "dependencies": [d.__dict__ for d in report.valid_dependencies],
        "milestones": [{**m, "category": "ai_recommended"} for m in milestone_tasks.values()],
        "recommended_tasks": [{**r, "category": "ai_recommended"} for r in recommended],
        "missing_prerequisites": missing_prerequisites,
        "categories": {
            "confirmed_commitments": len(tasks),
            "explicit_dependencies": sum(1 for d in report.valid_dependencies if d.kind == "explicit"),
            "ai_inferred_dependencies": sum(1 for d in report.valid_dependencies if d.kind == "inferred"),
            "ai_recommended_tasks": len(recommended),
        },
        "validation_status": "pending_review",
    }
    db.flush()
    return roadmap


def edit(db: Session, roadmap_id: str, payload: dict) -> Roadmap:
    """Human edit: produce a new version (created_by=user) re-validated from scratch."""
    old = db.get(Roadmap, roadmap_id)
    if not old:
        raise NotFound(f"Roadmap {roadmap_id} not found")
    c = old.content
    workstreams = payload.get("workstreams") or [
        {"name": w["name"], "description": w.get("description"), "task_ids": [t["task_id"] for t in w["tasks"]]}
        for w in c.get("workstreams", [])]
    deps = payload.get("dependencies")
    if deps is None:
        deps = [d for d in c.get("dependencies", []) if d.get("kind") == "inferred"]
    else:
        deps = [{**d, "kind": "inferred" if d.get("kind") != "explicit" else "explicit"} for d in deps
                if d.get("kind") != "explicit"]  # explicit deps always come from the tasks themselves
    milestones = payload.get("milestones")
    if milestones is None:
        milestones = c.get("milestones", [])
    return assemble(db, old.project_id, workstreams=workstreams, inferred=deps, milestones=milestones,
                    recommended=c.get("recommended_tasks", []), missing_prerequisites=c.get("missing_prerequisites", []),
                    created_by="user")


def latest(db: Session, project_id: str) -> Roadmap | None:
    return db.scalars(select(Roadmap).where(Roadmap.project_id == project_id).order_by(Roadmap.version.desc())).first()
