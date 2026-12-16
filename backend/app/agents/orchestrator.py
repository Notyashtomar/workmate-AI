"""LangGraph orchestration for one user instruction.

The graph decides the phase. Specialist work is done by registered tools, and
numbers in the final summary have to match those tools.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from datetime import datetime, timezone
from pathlib import Path

from typing import TypedDict

from langgraph.graph import END, StateGraph
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.llm import interpret_with_model, plan_with_model
from app.agents.planner import accept_model_plan, detect_intents, rule_plan
from app.agents.quality import validate_tool_result
from app.agents.tools import ToolContext, execute_tool
from app.core.config import get_settings
from app.core.database import session_scope
from app.models import (
    AIEmployee,
    ApprovalRequest,
    GeneratedDocument,
    Membership,
    Subtask,
    Task,
    UploadedFile,
    utcnow,
)
from app.services.audit import log_event, notify
from app.services.integrations import ConfigurationError, list_messages, perform_side_effect
from app.services.memory_store import visible_memory

logger = logging.getLogger(__name__)


class GraphState(TypedDict):
    task_id: str
    route: str


def _go(state: GraphState, route: str) -> GraphState:
    return {"task_id": state["task_id"], "route": route}


def aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _files(db: Session, task: Task) -> list[dict]:
    if not task.file_ids:
        return []
    rows = db.scalars(
        select(UploadedFile).where(UploadedFile.organisation_id == task.organisation_id, UploadedFile.id.in_(task.file_ids))
    ).all()
    by_id = {row.id: row for row in rows}
    settings = get_settings()
    files = []
    for file_id in task.file_ids:
        row = by_id.get(file_id)
        if row is None:
            continue
        files.append(
            {
                "id": row.id,
                "path": str(Path(settings.storage_path) / row.stored_name),
                "filename": row.filename,
                "extension": row.extension,
                "tags": row.tags or [],
            }
        )
    return files


def _permissions(db: Session, task: Task) -> set[str]:
    membership = db.scalar(select(Membership).where(Membership.organisation_id == task.organisation_id, Membership.user_id == task.user_id))
    if membership is None or membership.role is None:
        return set()
    return {link.permission.key for link in membership.role.permissions if link.permission is not None}


def _dependency_state(subtask: Subtask, by_key: dict[str, Subtask]) -> str:
    dependencies = []
    for key in subtask.depends_on or []:
        dependency = by_key.get(key)
        if dependency is None:
            return "blocked"
        dependencies.append(dependency)
    if any(item.status in {"pending", "running", "awaiting_approval"} for item in dependencies):
        return "waiting"
    if subtask.tool_name != "manager.consolidate" and any(item.status in {"failed", "skipped"} for item in dependencies):
        return "blocked"
    return "ready"


def _register_documents(db: Session, task: Task, subtask: Subtask, result: dict) -> None:
    documents = []
    for written in result.get("files_written") or []:
        document = GeneratedDocument(
            organisation_id=task.organisation_id,
            task_id=task.id,
            subtask_id=subtask.id,
            filename=written["filename"],
            kind=written["kind"],
            stored_name=written["stored_name"],
            size_bytes=int(written.get("size") or 0),
            created_by_agent=subtask.agent_slug,
        )
        db.add(document)
        db.flush()
        documents.append({"id": document.id, "filename": document.filename, "kind": document.kind})
    result.pop("files_written", None)
    result.pop("perform_side_effect", None)
    result.pop("side_effect_payload", None)
    if documents:
        result["documents"] = documents


def _apply_result(db: Session, task: Task, subtask: Subtask, result: dict) -> None:
    side_effect = result.get("perform_side_effect")
    if side_effect:
        effect = perform_side_effect(db, task.organisation_id, side_effect, result.get("side_effect_payload") or {})
        result["ok"] = effect["ok"]
        result["error"] = effect.get("error")
        result["retryable"] = False if side_effect in {"email.send", "calendar.create", "slack.post"} else effect.get("retryable", False)
        result["narrative"] = effect.get("narrative") or result.get("narrative")
        result["signals"] = {**(result.get("signals") or {}), **(effect.get("signals") or {})}
    started = aware(subtask.started_at) or utcnow()
    subtask.execution_ms = int((datetime.now(timezone.utc) - started).total_seconds() * 1000)
    subtask.completed_at = utcnow()
    trace = list(subtask.tool_trace or [])
    trace.append({"tool": subtask.tool_name, "ok": bool(result.get("ok")), "at": utcnow().isoformat()})
    subtask.tool_trace = trace
    if result.get("awaiting_approval"):
        approval = result.get("approval") or {}
        existing = db.scalar(select(ApprovalRequest).where(ApprovalRequest.subtask_id == subtask.id))
        if existing is None:
            db.add(
                ApprovalRequest(
                    organisation_id=task.organisation_id,
                    task_id=task.id,
                    subtask_id=subtask.id,
                    requested_by=task.user_id,
                    requested_by_agent=subtask.agent_slug,
                    action_type=approval.get("action_type") or subtask.tool_name,
                    title=approval.get("title") or "Approval required",
                    details=approval.get("details") or {},
                    consequences=approval.get("consequences") or "",
                )
            )
            notify(
                db,
                task.organisation_id,
                task.user_id,
                "Approval required",
                approval.get("title") or "An action is waiting for approval.",
                kind="approval",
                link=f"/approvals",
            )
        subtask.status = "awaiting_approval"
        subtask.output = result
        log_event(db, task.organisation_id, "approval.requested", approval.get("title") or subtask.tool_name, task_id=task.id, subtask_id=subtask.id)
        return
    valid, reason = validate_tool_result(result)
    if result.get("ok") and valid:
        _register_documents(db, task, subtask, result)
        subtask.status = "completed"
        subtask.error = None
        subtask.output = result
        if subtask.tool_name == "manager.consolidate":
            task.result = result
            task.narrative_source = result.get("narrative_source")
        return
    error = result.get("error") or reason
    if result.get("retryable") and subtask.retry_count < subtask.max_retries:
        subtask.retry_count += 1
        subtask.status = "pending"
        subtask.error = error
        subtask.output = result
        log_event(db, task.organisation_id, "subtask.retry", error, task_id=task.id, subtask_id=subtask.id, level="warning")
        return
    _register_documents(db, task, subtask, result)
    subtask.status = "failed"
    subtask.error = error
    subtask.output = result
    log_event(db, task.organisation_id, "subtask.failed", error, task_id=task.id, subtask_id=subtask.id, level="error")


def interpret(state: GraphState) -> GraphState:
    with session_scope() as db:
        task = db.get(Task, state["task_id"])
        if task is None:
            return _go(state, "finish")
        if task.cancel_requested:
            task.status = "cancelled"
            task.completed_at = utcnow()
            return _go(state, "finish")
        if task.started_at is None:
            task.started_at = utcnow()
        if task.status == "queued":
            task.status = "running"
        if task.interpretation:
            return _go(state, "plan")
        files = _files(db, task)
        steps, interpretation = rule_plan(task.instruction, file_extensions=[item["extension"] for item in files], file_text=" ".join(item["filename"] for item in files))
        if get_settings().openai_configured and not interpretation.get("clarifying_question"):
            model_interpretation = interpret_with_model(task.instruction)
            proposed = plan_with_model(task.instruction, steps)
            accepted = accept_model_plan(proposed, task.instruction, steps)
            if accepted:
                steps = accepted
                interpretation["planner"] = "model"
            if model_interpretation and model_interpretation.objective:
                interpretation["objective"] = model_interpretation.objective
            # The deterministic send detector remains authoritative.
            interpretation["requests_send"] = rule_plan(task.instruction)[1]["requests_send"]
        interpretation["steps"] = steps
        interpretation["intents"] = interpretation.get("intents") or detect_intents(task.instruction)
        task.interpretation = interpretation
        task.objective = interpretation.get("objective") or task.instruction
        task.planner = interpretation.get("planner")
        task.phase = "planned"
        log_event(
            db,
            task.organisation_id,
            "task.interpreted",
            f"Planner: {task.planner}.",
            task_id=task.id,
            payload={"intents": interpretation.get("intents"), "planner": task.planner},
        )
        if interpretation.get("clarifying_question"):
            task.status = "needs_input"
            task.phase = "needs_input"
            task.result = {"title": "More information needed", "narrative": interpretation["clarifying_question"], "ok": False}
            task.completed_at = utcnow()
            return _go(state, "finish")
    return _go(state, "plan")


def plan(state: GraphState) -> GraphState:
    with session_scope() as db:
        task = db.get(Task, state["task_id"])
        if task is None or task.status in {"cancelled", "needs_input"}:
            return _go(state, "finish")
        existing = db.scalars(select(Subtask).where(Subtask.task_id == task.id)).all()
        if existing:
            return _go(state, "execute")
        steps = (task.interpretation or {}).get("steps") or []
        for step in steps:
            db.add(
                Subtask(
                    organisation_id=task.organisation_id,
                    task_id=task.id,
                    key=step["key"],
                    description=step["description"],
                    agent_slug=step["agent"],
                    tool_name=step["tool"],
                    input_data=step.get("input") or {},
                    expected_output=step.get("expected_output") or "",
                    depends_on=step.get("depends_on") or [],
                    max_retries=get_settings().max_agent_retries,
                )
            )
        task.phase = "executing"
        log_event(db, task.organisation_id, "task.planned", f"{len(steps)} steps planned.", task_id=task.id)
    return _go(state, "execute")


def _build_context(db: Session, task: Task, subtask: Subtask, files: list[dict], prior: dict) -> ToolContext | dict:
    employee = db.scalar(select(AIEmployee).where(AIEmployee.organisation_id == task.organisation_id, AIEmployee.slug == subtask.agent_slug))
    if employee is None:
        return fail_context(f"No employee is assigned for {subtask.agent_slug}.")
    if employee.status != "active":
        return fail_context(f"{employee.name} is paused, so this step did not run.")
    if subtask.tool_name not in set(employee.tools or []):
        return fail_context(f"{employee.name} is not permitted to run {subtask.tool_name}.")
    approval = db.scalar(select(ApprovalRequest).where(ApprovalRequest.subtask_id == subtask.id))
    organisation_name = task.organisation_id
    from app.models import Organisation

    organisation = db.get(Organisation, task.organisation_id)
    if organisation is not None:
        organisation_name = organisation.name
    context = ToolContext(
        organisation_id=task.organisation_id,
        organisation_name=organisation_name,
        instruction=task.instruction,
        storage_dir=str(get_settings().storage_path),
        subtask_id=subtask.id,
        files=files,
        memory=visible_memory(db, task.organisation_id, task.user_id, subtask.agent_slug, task.id),
        permissions=_permissions(db, task),
        prior=prior,
        approval_status=None if approval is None else approval.status,
        edited_payload=None if approval is None else approval.edited_payload,
        input=subtask.input_data or {},
        top_n=int((task.interpretation or {}).get("top_n") or 5),
        system_instructions=employee.system_instructions,
    )
    if subtask.tool_name == "email.review_and_draft" and not context.input.get("compose"):
        email_files = [item for item in files if item["extension"] in {"eml", "csv"}]
        if not email_files:
            try:
                messages, provider = list_messages(db, task.organisation_id)
                for message in messages:
                    message["source"] = provider
                context.emails = messages
            except ConfigurationError as exc:
                context.email_error = str(exc)
            except Exception as exc:
                context.email_error = f"The mailbox could not be read: {exc}"
    return context


def fail_context(message: str) -> dict:
    return {"ok": False, "retryable": False, "error": message, "title": "Not run", "narrative": message, "metrics": [], "tables": []}


def execute(state: GraphState) -> GraphState:
    settings = get_settings()
    with session_scope() as db:
        task = db.get(Task, state["task_id"])
        if task is None:
            return _go(state, "finish")
        if task.cancel_requested:
            task.status = "cancelled"
            task.completed_at = utcnow()
            return _go(state, "finish")
        started = aware(task.started_at)
        if started and (datetime.now(timezone.utc) - started).total_seconds() > settings.task_timeout_seconds:
            task.status = "failed"
            task.error = "The task exceeded its time limit."
            task.completed_at = utcnow()
            for subtask in task.subtasks:
                if subtask.status in {"pending", "running"}:
                    subtask.status = "failed"
                    subtask.error = task.error
            return _go(state, "finish")
        subtasks = list(task.subtasks)
        by_key = {subtask.key: subtask for subtask in subtasks}
        blocked = [subtask for subtask in subtasks if subtask.status == "pending" and _dependency_state(subtask, by_key) == "blocked"]
        for subtask in blocked:
            subtask.status = "failed"
            subtask.error = "A previous step failed, so this step did not run."
            subtask.completed_at = utcnow()
        ready = [subtask for subtask in subtasks if subtask.status == "pending" and _dependency_state(subtask, by_key) == "ready"]
        if any(subtask.status == "awaiting_approval" for subtask in subtasks) and not ready:
            task.status = "awaiting_approval"
            task.phase = "awaiting_approval"
            return _go(state, "finish")
        if not ready:
            if any(subtask.status == "pending" for subtask in subtasks):
                for subtask in subtasks:
                    if subtask.status == "pending":
                        subtask.status = "failed"
                        subtask.error = "The plan could not be scheduled."
            return _go(state, "quality")
        files = _files(db, task)
        prior = {subtask.key: subtask.output or {} for subtask in subtasks if subtask.status == "completed" and subtask.output}
        jobs: list[tuple[str, str, object]] = []
        for subtask in ready:
            subtask.status = "running"
            subtask.started_at = utcnow()
            jobs.append((subtask.id, subtask.tool_name, _build_context(db, task, subtask, files, prior)))
        db.flush()
    results: dict[str, dict] = {}
    runnable = []
    for subtask_id, tool_name, built in jobs:
        if isinstance(built, dict):
            results[subtask_id] = built
        else:
            runnable.append((subtask_id, tool_name, built))
    if runnable:
        with ThreadPoolExecutor(max_workers=min(4, len(runnable))) as pool:
            futures = {
                pool.submit(execute_tool, tool_name, context): subtask_id
                for subtask_id, tool_name, context in runnable
            }
            for future, subtask_id in futures.items():
                try:
                    results[subtask_id] = future.result(timeout=settings.tool_timeout_seconds)
                except TimeoutError:
                    results[subtask_id] = {"ok": False, "retryable": True, "error": "The tool exceeded its time limit.", "title": "Timed out", "narrative": "The tool exceeded its time limit.", "metrics": [], "tables": []}
                except Exception:
                    logger.exception("Tool execution failed")
                    results[subtask_id] = {"ok": False, "retryable": True, "error": "The tool failed unexpectedly.", "title": "Failed", "narrative": "The tool failed unexpectedly.", "metrics": [], "tables": []}
    with session_scope() as db:
        task = db.get(Task, state["task_id"])
        if task is None:
            return _go(state, "finish")
        by_id = {subtask.id: subtask for subtask in task.subtasks}
        for subtask_id, result in results.items():
            subtask = by_id.get(subtask_id)
            if subtask is None:
                continue
            _apply_result(db, task, subtask, result)
        if any(subtask.status == "awaiting_approval" for subtask in task.subtasks):
            task.status = "awaiting_approval"
            task.phase = "awaiting_approval"
            return _go(state, "finish")
    return _go(state, "quality")


def quality(state: GraphState) -> GraphState:
    with session_scope() as db:
        task = db.get(Task, state["task_id"])
        if task is None or task.status in {"cancelled", "needs_input", "awaiting_approval"}:
            return _go(state, "finish")
        statuses = [subtask.status for subtask in task.subtasks]
        if any(status == "awaiting_approval" for status in statuses):
            task.status = "awaiting_approval"
            return _go(state, "finish")
        if any(status == "pending" for status in statuses):
            return _go(state, "execute")
    return _go(state, "finish")


def finish(state: GraphState) -> GraphState:
    with session_scope() as db:
        task = db.get(Task, state["task_id"])
        if task is None or task.status in {"needs_input", "awaiting_approval", "cancelled"}:
            return _go(state, "stop")
        subtasks = list(task.subtasks)
        core = [subtask for subtask in subtasks if subtask.tool_name not in {"manager.consolidate", "email.send", "calendar.create", "slack.post"}]
        if any(subtask.status == "pending" or subtask.status == "running" for subtask in subtasks):
            task.status = "failed"
            task.error = task.error or "Execution ended before every step finished."
        elif core and all(subtask.status == "failed" for subtask in core):
            task.status = "failed"
            task.error = task.error or "The specialist steps failed."
        elif any(subtask.status == "failed" for subtask in subtasks):
            task.status = "completed_with_exceptions"
        elif subtasks and all(subtask.status in {"completed", "skipped"} for subtask in subtasks):
            task.status = "completed"
        else:
            task.status = "failed"
            task.error = task.error or "The task did not produce a result."
        task.phase = task.status
        task.completed_at = utcnow()
        log_event(db, task.organisation_id, "task.finished", f"Status: {task.status}.", task_id=task.id, level="error" if task.status == "failed" else "info")
        notify(
            db,
            task.organisation_id,
            task.user_id,
            "Work finished" if task.status != "failed" else "Work failed",
            (task.objective or task.instruction)[:180],
            kind="task",
            link=f"/command/{task.id}",
        )
    return _go(state, "stop")


def _route(state: GraphState) -> str:
    return state.get("route") or "finish"


def build_graph():
    graph = StateGraph(GraphState)
    graph.add_node("interpret", interpret)
    graph.add_node("plan", plan)
    graph.add_node("execute", execute)
    graph.add_node("quality", quality)
    graph.add_node("finish", finish)
    graph.set_entry_point("interpret")
    graph.add_conditional_edges("interpret", _route, {"plan": "plan", "finish": "finish"})
    graph.add_conditional_edges("plan", _route, {"execute": "execute", "finish": "finish"})
    graph.add_conditional_edges("execute", _route, {"quality": "quality", "finish": "finish"})
    graph.add_conditional_edges("quality", _route, {"execute": "execute", "finish": "finish"})
    graph.add_edge("finish", END)
    return graph.compile()


_GRAPH = None


def get_graph():
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_graph()
    return _GRAPH


def run_task(task_id: str) -> None:
    try:
        get_graph().invoke({"task_id": task_id, "route": "interpret"}, {"recursion_limit": 40})
    except Exception:
        logger.exception("Orchestrator failed for task %s", task_id)
        with session_scope() as db:
            task = db.get(Task, task_id)
            if task is not None and task.status in {"queued", "running"}:
                task.status = "failed"
                task.error = "The orchestrator stopped unexpectedly. The server log has the detail."
                task.completed_at = utcnow()
                log_event(db, task.organisation_id, "task.failed", task.error, task_id=task.id, level="error")
