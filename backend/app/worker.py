"""Durable worker.

PostgreSQL is the queue of record. A task row moves from queued to running
with SKIP LOCKED when the database supports it, so two workers cannot take
the same task. Redis is not required for the queue.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.agents.orchestrator import aware, run_task
from app.core.config import get_settings
from app.core.database import session_scope
from app.models import Task, WorkflowExecution
from app.services.audit import log_event
from app.services.workflow_runner import enqueue_due_workflows, run_workflow_execution

logger = logging.getLogger(__name__)


def recover_stale() -> None:
    settings = get_settings()
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=settings.task_timeout_seconds)
    with session_scope() as db:
        tasks = db.scalars(select(Task).where(Task.status == "running")).all()
        for task in tasks:
            started = aware(task.started_at)
            if started and started < cutoff:
                task.status = "failed"
                task.error = "The worker recovered this task after it exceeded the time limit."
                task.completed_at = datetime.now(timezone.utc)
                log_event(db, task.organisation_id, "task.recovered", task.error, task_id=task.id, level="error")


def claim_task() -> str | None:
    with session_scope() as db:
        statement = select(Task).where(Task.status == "queued").order_by(Task.created_at).limit(1)
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            statement = statement.with_for_update(skip_locked=True)
        task = db.scalar(statement)
        if task is None:
            return None
        task.status = "running"
        return task.id


def claim_workflow() -> str | None:
    with session_scope() as db:
        statement = select(WorkflowExecution).where(WorkflowExecution.status == "queued").order_by(WorkflowExecution.created_at).limit(1)
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            statement = statement.with_for_update(skip_locked=True)
        execution = db.scalar(statement)
        if execution is None:
            return None
        execution.status = "running"
        return execution.id


def worker_once() -> bool:
    recover_stale()
    task_id = claim_task()
    if task_id:
        run_task(task_id)
        return True
    execution_id = claim_workflow()
    if execution_id:
        run_workflow_execution(execution_id)
        return True
    enqueue_due_workflows()
    return False


def worker_loop(stop: threading.Event) -> None:
    while not stop.is_set():
        worked = False
        try:
            worked = worker_once()
        except Exception:
            logger.exception("Worker iteration failed")
        if not worked:
            stop.wait(get_settings().worker_poll_seconds)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    worker_loop(threading.Event())
