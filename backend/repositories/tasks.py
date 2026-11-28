"""Task updates always go through here so every modification lands in task_history."""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from database.models import ActionItem, TaskHistory


def _s(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, (list, dict)):
        import json

        return json.dumps(v)
    return str(v)


def record(db: Session, task_id: str, field: str, old: Any, new: Any, *, changed_by: str = "user",
           meeting_id: str | None = None, reason: str | None = None) -> None:
    db.add(TaskHistory(task_id=task_id, field=field, old_value=_s(old), new_value=_s(new), changed_by=changed_by,
                       meeting_id=meeting_id, reason=reason))


def apply_changes(db: Session, task: ActionItem, changes: dict[str, Any], *, changed_by: str = "user",
                  meeting_id: str | None = None, reason: str | None = None, human: bool = True) -> list[str]:
    changed = []
    for field, new in changes.items():
        old = getattr(task, field)
        if old == new:
            continue
        setattr(task, field, new)
        record(db, task.id, field, old, new, changed_by=changed_by, meeting_id=meeting_id, reason=reason)
        changed.append(field)
    if changed and human:
        task.is_human_edited = True
    return changed
