"""Memory visible to one agent during one task.

Organisation memory is shared. User memory overrides it for that user.
Agent memory is visible only to that agent. Task memory is visible only on
that task. Other users' notes are not returned.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Memory


def visible_memory(db: Session, organisation_id: str, user_id: str, agent_slug: str, task_id: str | None) -> dict[str, str]:
    rows = db.scalars(select(Memory).where(Memory.organisation_id == organisation_id)).all()
    layers: dict[str, dict[str, str]] = {"organisation": {}, "agent": {}, "task": {}, "user": {}}
    for row in rows:
        if row.scope == "organisation":
            layers["organisation"][row.key] = row.content
        elif row.scope == "agent" and row.agent_slug == agent_slug:
            layers["agent"][row.key] = row.content
        elif row.scope == "task" and task_id and row.task_id == task_id:
            layers["task"][row.key] = row.content
        elif row.scope == "user" and row.user_id == user_id:
            layers["user"][row.key] = row.content
    merged: dict[str, str] = {}
    for scope in ("organisation", "agent", "task", "user"):
        merged.update(layers[scope])
    return merged
