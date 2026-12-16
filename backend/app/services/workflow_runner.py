"""Run a saved workflow definition with the same tools as the orchestrator."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from croniter import croniter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.tools import ToolContext, execute_tool
from app.core.config import get_settings
from app.core.database import session_scope
from app.models import ApprovalRequest, GeneratedDocument, Membership, Organisation, UploadedFile, Workflow, WorkflowExecution, utcnow
from app.services.audit import log_event, notify
from app.services.integrations import perform_side_effect
from app.services.memory_store import visible_memory
from app.services.workflow_engine import evaluate_condition, next_wave, retry_decision

logger = logging.getLogger(__name__)

SIDE_EFFECTS = {"email.send": "email.send", "calendar.create": "calendar.create", "slack.post": "slack.post"}


def aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def is_due(cron: str, timezone_name: str, last_run: datetime | None, now: datetime) -> bool:
    try:
        zone = ZoneInfo(timezone_name or "UTC")
    except Exception:
        zone = ZoneInfo("UTC")
    local_now = now.astimezone(zone).replace(second=0, microsecond=0)
    if last_run is not None:
        last_local = aware(last_run).astimezone(zone).replace(second=0, microsecond=0)
        if last_local == local_now:
            return False
    nxt = croniter(cron, local_now - timedelta(minutes=1)).get_next(datetime)
    if nxt.tzinfo is None:
        nxt = nxt.replace(tzinfo=zone)
    return nxt.replace(second=0, microsecond=0) == local_now


def enqueue_due_workflows(now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    created = 0
    with session_scope() as db:
        workflows = db.scalars(
            select(Workflow).where(Workflow.enabled.is_(True), Workflow.is_template.is_(False), Workflow.trigger_type == "schedule")
        ).all()
        for workflow in workflows:
            if not workflow.cron:
                continue
            try:
                due = is_due(workflow.cron, workflow.timezone, workflow.last_run_at, now)
            except Exception:
                logger.warning("Workflow %s has an invalid schedule.", workflow.id, exc_info=True)
                continue
            if not due:
                continue
            db.add(
                WorkflowExecution(
                    organisation_id=workflow.organisation_id,
                    workflow_id=workflow.id,
                    trigger="schedule",
                    status="queued",
                )
            )
            workflow.last_run_at = now
            created += 1
            log_event(db, workflow.organisation_id, "workflow.scheduled", workflow.name, payload={"workflow_id": workflow.id})
    return created


def _permissions(db: Session, organisation_id: str, user_id: str | None) -> set[str]:
    if not user_id:
        return {"files.read", "tasks.read", "reports.read"}
    membership = db.scalar(select(Membership).where(Membership.organisation_id == organisation_id, Membership.user_id == user_id))
    if membership is None:
        return set()
    return {link.permission.key for link in membership.role.permissions if link.permission is not None}


def _files_by_ids(db: Session, organisation_id: str, file_ids: list[str]) -> list[dict]:
    if not file_ids:
        return []
    rows = db.scalars(select(UploadedFile).where(UploadedFile.organisation_id == organisation_id, UploadedFile.id.in_(file_ids))).all()
    by_id = {row.id: row for row in rows}
    settings = get_settings()
    return [
        {
            "id": row.id,
            "path": str(Path(settings.storage_path) / row.stored_name),
            "filename": row.filename,
            "extension": row.extension,
            "tags": row.tags or [],
        }
        for file_id in file_ids
        if (row := by_id.get(file_id)) is not None
    ]


def _select_files(db: Session, organisation_id: str, tags: list[str]) -> list[dict]:
    rows = db.scalars(select(UploadedFile).where(UploadedFile.organisation_id == organisation_id).order_by(UploadedFile.created_at.desc())).all()
    settings = get_settings()
    selected = []
    wanted = {tag.lower() for tag in tags}
    for row in rows:
        row_tags = {str(tag).lower() for tag in row.tags or []}
        if wanted and not wanted.intersection(row_tags):
            continue
        selected.append(
            {
                "id": row.id,
                "path": str(Path(settings.storage_path) / row.stored_name),
                "filename": row.filename,
                "extension": row.extension,
                "tags": row.tags or [],
            }
        )
    return selected


def run_workflow_execution(execution_id: str) -> None:
    with session_scope() as db:
        execution = db.get(WorkflowExecution, execution_id)
        if execution is None:
            return
        workflow = db.get(Workflow, execution.workflow_id)
        if workflow is None:
            execution.status = "failed"
            execution.error = "The workflow no longer exists."
            return
        execution.status = "running"
        execution.started_at = execution.started_at or utcnow()
        definition = workflow.definition or {}
        nodes = list(definition.get("nodes") or [])
        edges = list(definition.get("edges") or [])
        results = dict(execution.node_results or {})
        paused = (execution.context or {}).get("paused_node")
        if paused:
            results.pop(paused, None)
        cached_ids = [item.get("id") for item in (execution.context or {}).get("file_cache") or [] if item.get("id")]
        files = _files_by_ids(db, workflow.organisation_id, cached_ids)
        organisation = db.get(Organisation, workflow.organisation_id)
        user_id = execution.triggered_by
        permissions = _permissions(db, workflow.organisation_id, user_id)
        memory_user = user_id or workflow.created_by or ""
        skipped: set[str] = {node_id for node_id, result in results.items() if isinstance(result, dict) and result.get("skipped")}
        status = "running"
        error = None
        safety = 0
        while status == "running" and safety < 40:
            safety += 1
            wave = next_wave(nodes, edges, results, skipped)
            if wave["blocked"]:
                status = "failed"
                error = "The workflow could not continue because a step is waiting on a result that will not arrive."
                break
            if wave["done"]:
                status = "completed"
                break
            for node in wave["skip"]:
                skipped.add(node["id"])
                results[node["id"]] = {
                    "ok": True,
                    "skipped": True,
                    "passed": False,
                    "title": node.get("data", {}).get("label") or "Skipped",
                    "narrative": "This step was skipped because its condition was not met.",
                }
            for node in wave["ready"]:
                node_type = node.get("type")
                data = node.get("data") or {}
                if node_type == "trigger":
                    results[node["id"]] = {"ok": True, "passed": True, "title": data.get("label") or "Trigger", "narrative": "Trigger accepted."}
                    continue
                if node_type == "condition":
                    passed, message = evaluate_condition(data, results)
                    results[node["id"]] = {
                        "ok": not message,
                        "passed": passed,
                        "title": data.get("label") or "Condition",
                        "narrative": message or ("Condition passed." if passed else "Condition did not pass."),
                        "error": message or None,
                    }
                    if message:
                        status = "failed"
                        error = message
                    continue
                if node_type == "files":
                    files = _select_files(db, workflow.organisation_id, data.get("tags") or [])
                    if not files:
                        results[node["id"]] = {
                            "ok": False,
                            "title": data.get("label") or "Files",
                            "narrative": "No uploaded files matched the requested tags.",
                            "error": "No uploaded files matched the requested tags.",
                        }
                        status = "failed"
                        error = results[node["id"]]["error"]
                        break
                    results[node["id"]] = {
                        "ok": True,
                        "passed": True,
                        "title": data.get("label") or "Files",
                        "narrative": f"Selected {len(files)} file(s).",
                        "signals": {"file_count": len(files)},
                    }
                    continue
                if node_type != "tool":
                    results[node["id"]] = {"ok": False, "error": f"Unknown step type {node_type}.", "title": "Unknown step", "narrative": f"Unknown step type {node_type}."}
                    status = "failed"
                    error = results[node["id"]]["error"]
                    break
                tool_name = data.get("tool")
                attempts = 0
                max_retries = int(data.get("max_retries") or 0)
                agent_slug = data.get("agent") or "orchestrator"
                while True:
                    approval = db.scalar(
                        select(ApprovalRequest).where(
                            ApprovalRequest.workflow_execution_id == execution.id,
                            ApprovalRequest.action_type == SIDE_EFFECTS.get(tool_name, tool_name),
                        )
                    )
                    context = ToolContext(
                        organisation_id=workflow.organisation_id,
                        organisation_name=organisation.name if organisation else "Workspace",
                        instruction=f"{workflow.name}. {workflow.description}".strip(),
                        storage_dir=str(get_settings().storage_path),
                        subtask_id=f"{execution.id}-{node['id']}",
                        files=files,
                        memory=visible_memory(db, workflow.organisation_id, memory_user, agent_slug, None),
                        permissions=permissions,
                        prior=results,
                        approval_status=None if approval is None else approval.status,
                        edited_payload=None if approval is None else approval.edited_payload,
                        input=data.get("input") or {},
                        top_n=int(data.get("top_n") or 5),
                    )
                    result = execute_tool(tool_name, context)
                    if result.get("perform_side_effect"):
                        effect = perform_side_effect(db, workflow.organisation_id, result["perform_side_effect"], result.get("side_effect_payload") or {})
                        result["ok"] = effect["ok"]
                        result["error"] = effect.get("error")
                        result["narrative"] = effect.get("narrative") or result.get("narrative")
                        result["retryable"] = False
                    if result.get("awaiting_approval") and (approval is None or approval.status == "pending"):
                        if approval is None:
                            payload = result.get("approval") or {}
                            db.add(
                                ApprovalRequest(
                                    organisation_id=workflow.organisation_id,
                                    workflow_execution_id=execution.id,
                                    requested_by=user_id,
                                    requested_by_agent=agent_slug,
                                    action_type=payload.get("action_type") or tool_name,
                                    title=payload.get("title") or "Approval required",
                                    details=payload.get("details") or {},
                                    consequences=payload.get("consequences") or "",
                                )
                            )
                        results[node["id"]] = result
                        execution.node_results = results
                        execution.context = {"paused_node": node["id"], "file_cache": _public_files(files)}
                        execution.status = "awaiting_approval"
                        if user_id:
                            notify(db, workflow.organisation_id, user_id, "Workflow needs approval", workflow.name, kind="approval", link="/approvals")
                        return
                    decision = retry_decision(result, attempts, max_retries)
                    result["attempts"] = attempts + 1
                    if decision == "retry":
                        attempts += 1
                        continue
                    for written in result.get("files_written") or []:
                        db.add(
                            GeneratedDocument(
                                organisation_id=workflow.organisation_id,
                                workflow_execution_id=execution.id,
                                filename=written["filename"],
                                kind=written["kind"],
                                stored_name=written["stored_name"],
                                size_bytes=int(written.get("size") or 0),
                                created_by_agent=agent_slug,
                            )
                        )
                    result.pop("files_written", None)
                    result.pop("perform_side_effect", None)
                    result.pop("side_effect_payload", None)
                    results[node["id"]] = result
                    if decision == "fail":
                        status = "failed"
                        error = result.get("error") or f"{data.get('label') or tool_name} failed."
                    break
                if status == "failed":
                    break
            execution.node_results = results
            execution.context = {"file_cache": _public_files(files)}
        execution.node_results = results
        execution.status = status
        execution.error = error
        execution.completed_at = utcnow()
        log_event(
            db,
            workflow.organisation_id,
            "workflow.finished",
            f"{workflow.name}: {status}.",
            workflow_execution_id=execution.id,
            level="error" if status == "failed" else "info",
        )


def _public_files(files: list[dict]) -> list[dict]:
    return [{"id": item.get("id"), "filename": item.get("filename"), "extension": item.get("extension"), "tags": item.get("tags")} for item in files]
