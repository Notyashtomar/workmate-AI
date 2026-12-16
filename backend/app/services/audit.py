"""Execution history and in-app notifications."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import ExecutionLog, Notification


def log_event(
    db: Session,
    organisation_id: str,
    event: str,
    message: str,
    *,
    task_id: str | None = None,
    subtask_id: str | None = None,
    workflow_execution_id: str | None = None,
    level: str = "info",
    payload: dict | None = None,
) -> None:
    db.add(
        ExecutionLog(
            organisation_id=organisation_id,
            task_id=task_id,
            subtask_id=subtask_id,
            workflow_execution_id=workflow_execution_id,
            level=level,
            event=event,
            message=message,
            payload=payload or {},
        )
    )


def notify(
    db: Session,
    organisation_id: str,
    user_id: str,
    title: str,
    body: str,
    *,
    kind: str = "info",
    link: str | None = None,
) -> None:
    db.add(
        Notification(
            organisation_id=organisation_id,
            user_id=user_id,
            title=title,
            body=body,
            kind=kind,
            link=link,
        )
    )
