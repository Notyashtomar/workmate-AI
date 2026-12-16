"""HTTP API for the workspace."""

from __future__ import annotations

import hashlib
import io
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Context, get_context, require
from app.core.config import get_settings
from app.core.database import database_fallback, engine, get_db, resolved_database_url
from app.core.rate_limit import client_key, enforce, redis_status
from app.core.security import (
    create_access_token,
    create_oauth_state,
    decode_jwt,
    hash_password,
    hash_token,
    new_refresh_token,
    validate_password_strength,
    verify_password,
)
from app.models import (
    AIEmployee,
    ApprovalRequest,
    ExecutionLog,
    GeneratedDocument,
    Integration,
    Membership,
    Memory,
    Notification,
    Organisation,
    Role,
    SessionToken,
    Subtask,
    Task,
    UploadedFile,
    User,
    Workflow,
    WorkflowExecution,
    new_id,
    utcnow,
)
from app.services.audit import log_event, notify
from app.services.email_engine import parse_eml
from app.services.integrations import (
    CATALOG,
    ConfigurationError,
    assert_safe_select,
    authorization_url,
    disconnect,
    list_messages,
    missing_env,
    public_database_target,
    run_saved_query,
    save_database,
    save_oauth,
)
from app.services.seed import ensure_foundation, provision_organisation
from app.services.storage import resolve_storage
from app.services.tabular import load_tables, profile_frame

router = APIRouter()
ALLOWED_EXTENSIONS = {"xlsx", "csv", "pdf", "docx", "txt", "eml"}


class RegisterIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    password: str
    organisation_name: str = Field(min_length=2, max_length=200)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class RefreshIn(BaseModel):
    refresh_token: str | None = None


class TaskIn(BaseModel):
    instruction: str = Field(min_length=1, max_length=8000)
    file_ids: list[str] = Field(default_factory=list)
    idempotency_key: str | None = None


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    file_ids: list[str]


class DecisionIn(BaseModel):
    decision: str
    note: str = ""
    edited_payload: dict | None = None


class MemoryIn(BaseModel):
    scope: str
    key: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=20000)
    agent_slug: str | None = None


class MemberIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=200)
    role: str
    password: str | None = None


class OrgIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)


class EmployeeIn(BaseModel):
    status: str | None = None
    system_instructions: str | None = None


class WorkflowIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    description: str = ""
    trigger_type: str = "manual"
    cron: str | None = None
    timezone: str = "UTC"
    definition: dict = Field(default_factory=dict)
    enabled: bool = False


class DatabaseIn(BaseModel):
    connection_url: str


class QueryIn(BaseModel):
    sql: str


def iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def public_result(result: dict | None) -> dict | None:
    if not isinstance(result, dict):
        return result
    hidden = {"files_written", "perform_side_effect", "side_effect_payload"}
    cleaned = {}
    for key, value in result.items():
        if key in hidden:
            continue
        if key == "signals" and isinstance(value, dict):
            cleaned[key] = {name: item for name, item in value.items() if name != "rows"}
        else:
            cleaned[key] = value
    return cleaned


def set_cookies(response, access: str, refresh: str) -> None:
    settings = get_settings()
    response.set_cookie("wm_access", access, httponly=True, samesite="lax", secure=settings.cookie_secure, max_age=settings.access_token_minutes * 60, path="/")
    response.set_cookie("wm_refresh", refresh, httponly=True, samesite="lax", secure=settings.cookie_secure, max_age=settings.refresh_token_days * 86400, path="/")


def clear_cookies(response) -> None:
    response.delete_cookie("wm_access", path="/")
    response.delete_cookie("wm_refresh", path="/")


def auth_response(db: Session, request: Request, user: User, organisation_id: str | None):
    from fastapi.responses import JSONResponse

    carrier = JSONResponse({})
    tokens = issue_session(db, carrier, user, organisation_id, request.headers.get("user-agent"))
    response = JSONResponse({"user": user_payload(db, user, organisation_id), **tokens})
    for cookie in carrier.headers.getlist("set-cookie"):
        response.headers.append("set-cookie", cookie)
    return response


def issue_session(db: Session, response, user: User, organisation_id: str | None, user_agent: str | None) -> dict:
    settings = get_settings()
    access = create_access_token(user.id, organisation_id)
    refresh = new_refresh_token()
    db.add(
        SessionToken(
            user_id=user.id,
            refresh_token_hash=hash_token(refresh),
            expires_at=datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_days),
            user_agent=(user_agent or "")[:300],
        )
    )
    set_cookies(response, access, refresh)
    return {"access_token": access, "token_type": "bearer"}


def user_payload(db: Session, user: User, organisation_id: str | None = None) -> dict:
    memberships = db.scalars(select(Membership).where(Membership.user_id == user.id)).all()
    organisations = []
    current = None
    for membership in memberships:
        permissions = sorted(link.permission.key for link in membership.role.permissions if link.permission is not None)
        item = {
            "id": membership.organisation_id,
            "name": membership.organisation.name,
            "slug": membership.organisation.slug,
            "role": membership.role.name,
            "permissions": permissions,
        }
        organisations.append(item)
        if membership.organisation_id == organisation_id:
            current = item
    if current is None and organisations:
        current = organisations[0]
    return {"id": user.id, "email": user.email, "full_name": user.full_name, "organisation": current, "organisations": organisations}


def task_payload(db: Session, task: Task) -> dict:
    subtasks = db.scalars(select(Subtask).where(Subtask.task_id == task.id).order_by(Subtask.created_at)).all()
    documents = db.scalars(select(GeneratedDocument).where(GeneratedDocument.task_id == task.id).order_by(GeneratedDocument.created_at)).all()
    return {
        "id": task.id,
        "instruction": task.instruction,
        "objective": task.objective,
        "status": task.status,
        "phase": task.phase,
        "planner": task.planner,
        "narrative_source": task.narrative_source,
        "error": task.error,
        "file_ids": task.file_ids or [],
        "interpretation": task.interpretation,
        "result": public_result(task.result),
        "created_at": iso(task.created_at),
        "started_at": iso(task.started_at),
        "completed_at": iso(task.completed_at),
        "subtasks": [
            {
                "id": subtask.id,
                "key": subtask.key,
                "description": subtask.description,
                "agent_slug": subtask.agent_slug,
                "tool_name": subtask.tool_name,
                "status": subtask.status,
                "retry_count": subtask.retry_count,
                "execution_ms": subtask.execution_ms,
                "error": subtask.error,
                "expected_output": subtask.expected_output,
                "depends_on": subtask.depends_on or [],
                "output": public_result(subtask.output),
                "started_at": iso(subtask.started_at),
                "completed_at": iso(subtask.completed_at),
            }
            for subtask in subtasks
        ],
        "documents": [{"id": document.id, "filename": document.filename, "kind": document.kind, "created_by_agent": document.created_by_agent} for document in documents],
    }


def _owned_files(db: Session, organisation_id: str, file_ids: list[str]) -> list[UploadedFile]:
    if not file_ids:
        return []
    rows = db.scalars(select(UploadedFile).where(UploadedFile.organisation_id == organisation_id, UploadedFile.id.in_(file_ids))).all()
    found = {row.id for row in rows}
    missing = [file_id for file_id in file_ids if file_id not in found]
    if missing:
        raise HTTPException(status_code=404, detail="One or more files are not in this workspace.")
    return list(rows)


@router.get("/health")
def health() -> dict:
    redis_ok, redis_detail = redis_status()
    return {
        "status": "ok",
        "database_dialect": engine.dialect.name,
        "database_fallback": database_fallback,
        "redis": redis_ok,
        "redis_detail": redis_detail,
    }


@router.get("/system/status")
def system_status(context: Context = Depends(get_context)) -> dict:
    settings = get_settings()
    redis_ok, redis_detail = redis_status()
    return {
        "environment": settings.environment,
        "database_dialect": engine.dialect.name,
        "database_fallback": database_fallback,
        "database": resolved_database_url.split("@")[-1],
        "redis": redis_ok,
        "redis_detail": redis_detail,
        "openai": settings.openai_configured,
        "openai_model": settings.openai_model if settings.openai_configured else None,
        "search": "tavily" if settings.tavily_api_key else "best_effort",
        "encryption": settings.encryption_configured,
        "worker_embedded": settings.embedded_worker,
        "organisation": context.organisation.name,
    }


@router.post("/auth/register")
def register(body: RegisterIn, request: Request, db: Session = Depends(get_db)):
    enforce(client_key(request, "register"), 10, 60)
    problem = validate_password_strength(body.password)
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    ensure_foundation(db)
    if db.scalar(select(User).where(User.email == body.email.lower())):
        raise HTTPException(status_code=409, detail="An account with that email already exists.")
    user = User(email=body.email.lower(), full_name=body.full_name.strip(), password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    organisation = provision_organisation(db, user, body.organisation_name.strip())
    return auth_response(db, request, user, organisation.id)


@router.post("/auth/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    enforce(client_key(request, "login"), 10, 60)
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="This account is disabled.")
    membership = db.scalar(select(Membership).where(Membership.user_id == user.id))
    organisation_id = membership.organisation_id if membership else None
    return auth_response(db, request, user, organisation_id)


@router.post("/auth/refresh")
def refresh(body: RefreshIn, request: Request, db: Session = Depends(get_db)):
    token = body.refresh_token or request.cookies.get("wm_refresh")
    if not token:
        raise HTTPException(status_code=401, detail="Sign in required.")
    row = db.scalar(select(SessionToken).where(SessionToken.refresh_token_hash == hash_token(token)))
    now = datetime.now(timezone.utc)
    if row is None or row.revoked_at is not None:
        raise HTTPException(status_code=401, detail="Sign in required.")
    expires = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
    if expires < now:
        raise HTTPException(status_code=401, detail="Sign in required.")
    row.revoked_at = now
    user = db.get(User, row.user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in required.")
    membership = db.scalar(select(Membership).where(Membership.user_id == user.id))
    organisation_id = membership.organisation_id if membership else None
    return auth_response(db, request, user, organisation_id)


@router.post("/auth/logout")
def logout(request: Request, db: Session = Depends(get_db)):
    token = request.cookies.get("wm_refresh")
    if token:
        row = db.scalar(select(SessionToken).where(SessionToken.refresh_token_hash == hash_token(token), SessionToken.revoked_at.is_(None)))
        if row is not None:
            row.revoked_at = utcnow()
    from fastapi.responses import JSONResponse

    response = JSONResponse({"ok": True})
    clear_cookies(response)
    return response


@router.get("/auth/me")
def me(context: Context = Depends(get_context)) -> dict:
    return user_payload(context.db, context.user, context.organisation.id)


@router.post("/auth/switch-organisation")
def switch_organisation(payload: dict, request: Request, context: Context = Depends(get_context)):
    organisation_id = str(payload.get("organisation_id") or "")
    membership = context.db.scalar(select(Membership).where(Membership.user_id == context.user.id, Membership.organisation_id == organisation_id))
    if membership is None:
        raise HTTPException(status_code=404, detail="Workspace not found.")
    return auth_response(context.db, request, context.user, organisation_id)


@router.get("/employees")
def employees(context: Context = Depends(require("tasks.read"))) -> list[dict]:
    rows = context.db.scalars(select(AIEmployee).where(AIEmployee.organisation_id == context.organisation.id).order_by(AIEmployee.kind, AIEmployee.name)).all()
    payload = []
    for employee in rows:
        subtasks = context.db.scalars(select(Subtask).where(Subtask.organisation_id == context.organisation.id, Subtask.agent_slug == employee.slug)).all()
        durations = [subtask.execution_ms for subtask in subtasks if subtask.execution_ms]
        payload.append(
            {
                "id": employee.id,
                "slug": employee.slug,
                "name": employee.name,
                "title": employee.title,
                "department": employee.department,
                "kind": employee.kind,
                "description": employee.description,
                "status": employee.status,
                "capabilities": employee.capabilities,
                "tools": employee.tools,
                "assigned": len(subtasks),
                "succeeded": sum(1 for subtask in subtasks if subtask.status == "completed"),
                "failed": sum(1 for subtask in subtasks if subtask.status == "failed"),
                "average_seconds": round(sum(durations) / len(durations) / 1000, 2) if durations else None,
            }
        )
    return payload


@router.get("/employees/{employee_id}")
def employee_detail(employee_id: str, context: Context = Depends(require("tasks.read"))) -> dict:
    employee = context.db.get(AIEmployee, employee_id)
    if employee is None or employee.organisation_id != context.organisation.id:
        raise HTTPException(status_code=404, detail="Employee not found.")
    subtasks = context.db.scalars(
        select(Subtask).where(Subtask.organisation_id == context.organisation.id, Subtask.agent_slug == employee.slug).order_by(Subtask.created_at.desc()).limit(20)
    ).all()
    durations = [subtask.execution_ms for subtask in context.db.scalars(select(Subtask).where(Subtask.organisation_id == context.organisation.id, Subtask.agent_slug == employee.slug)).all() if subtask.execution_ms]
    return {
        "id": employee.id,
        "slug": employee.slug,
        "name": employee.name,
        "title": employee.title,
        "department": employee.department,
        "kind": employee.kind,
        "description": employee.description,
        "status": employee.status,
        "capabilities": employee.capabilities,
        "tools": employee.tools,
        "permissions": employee.permissions,
        "system_instructions": employee.system_instructions,
        "assigned": len(durations) or len(subtasks),
        "average_seconds": round(sum(durations) / len(durations) / 1000, 2) if durations else None,
        "history": [
            {"id": subtask.id, "task_id": subtask.task_id, "description": subtask.description, "tool_name": subtask.tool_name, "status": subtask.status, "error": subtask.error, "execution_ms": subtask.execution_ms, "created_at": iso(subtask.created_at)}
            for subtask in subtasks
        ],
    }


@router.patch("/employees/{employee_id}")
def update_employee(employee_id: str, body: EmployeeIn, context: Context = Depends(require("employees.manage"))) -> dict:
    employee = context.db.get(AIEmployee, employee_id)
    if employee is None or employee.organisation_id != context.organisation.id:
        raise HTTPException(status_code=404, detail="Employee not found.")
    if body.status is not None:
        if body.status not in {"active", "paused"}:
            raise HTTPException(status_code=400, detail="Status must be active or paused.")
        employee.status = body.status
    if body.system_instructions is not None:
        employee.system_instructions = body.system_instructions[:8000]
    log_event(context.db, context.organisation.id, "employee.updated", employee.name)
    return {"id": employee.id, "status": employee.status}


@router.post("/tasks")
def create_task(body: TaskIn, context: Context = Depends(require("tasks.create"))) -> dict:
    enforce(f"tasks:{context.user.id}", 30, 3600)
    instruction = body.instruction.strip()
    if not instruction:
        raise HTTPException(status_code=400, detail="Write an instruction first.")
    key = (body.idempotency_key or "").strip() or None
    if key:
        existing = context.db.scalar(select(Task).where(Task.organisation_id == context.organisation.id, Task.idempotency_key == key))
        if existing is not None:
            return task_payload(context.db, existing)
    _owned_files(context.db, context.organisation.id, body.file_ids)
    task = Task(
        organisation_id=context.organisation.id,
        user_id=context.user.id,
        instruction=instruction,
        file_ids=body.file_ids,
        idempotency_key=key,
        status="queued",
    )
    context.db.add(task)
    context.db.flush()
    log_event(context.db, context.organisation.id, "task.queued", instruction[:180], task_id=task.id)
    notify(context.db, context.organisation.id, context.user.id, "Work queued", instruction[:160], kind="task", link=f"/command/{task.id}")
    return task_payload(context.db, task)


@router.get("/tasks")
def list_tasks(context: Context = Depends(require("tasks.read")), limit: int = 30) -> list[dict]:
    rows = context.db.scalars(select(Task).where(Task.organisation_id == context.organisation.id).order_by(Task.created_at.desc()).limit(min(limit, 100))).all()
    return [
        {"id": task.id, "instruction": task.instruction, "objective": task.objective, "status": task.status, "planner": task.planner, "created_at": iso(task.created_at), "completed_at": iso(task.completed_at)}
        for task in rows
    ]


@router.get("/tasks/{task_id}")
def get_task(task_id: str, context: Context = Depends(require("tasks.read"))) -> dict:
    task = context.db.get(Task, task_id)
    if task is None or task.organisation_id != context.organisation.id:
        raise HTTPException(status_code=404, detail="Task not found.")
    return task_payload(context.db, task)


@router.post("/tasks/{task_id}/cancel")
def cancel_task(task_id: str, context: Context = Depends(require("tasks.create"))) -> dict:
    task = context.db.get(Task, task_id)
    if task is None or task.organisation_id != context.organisation.id or task.user_id != context.user.id and "employees.manage" not in context.permissions:
        raise HTTPException(status_code=404, detail="Task not found.")
    task.cancel_requested = True
    if task.status == "queued":
        task.status = "cancelled"
        task.completed_at = utcnow()
    log_event(context.db, context.organisation.id, "task.cancel_requested", task.instruction[:160], task_id=task.id)
    return task_payload(context.db, task)


def _validate_upload(filename: str, content: bytes) -> str:
    extension = Path(filename).suffix.lower().lstrip(".")
    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Upload an xlsx, csv, pdf, docx, txt, or eml file.")
    if not content:
        raise HTTPException(status_code=400, detail="The file is empty.")
    if len(content) > get_settings().max_upload_mb * 1024 * 1024:
        raise HTTPException(status_code=400, detail=f"Files must be under {get_settings().max_upload_mb} MB.")
    if extension == "pdf" and not content.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="That file is not a PDF.")
    if extension in {"xlsx", "docx"}:
        if not content.startswith(b"PK"):
            raise HTTPException(status_code=400, detail="That file is not a valid Office document.")
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                if any(name.lower().endswith("vbaproject.bin") for name in archive.namelist()):
                    raise HTTPException(status_code=400, detail="Macro-enabled files are not accepted.")
        except zipfile.BadZipFile as exc:
            raise HTTPException(status_code=400, detail="That file could not be read as a document.") from exc
    return extension


@router.post("/files")
async def upload_file(file: UploadFile = File(...), tags: str = Form(""), context: Context = Depends(require("files.write"))):
    content = await file.read()
    extension = _validate_upload(file.filename or "upload", content)
    stored = f"{context.organisation.id}/uploads/{new_id()}.{extension}"
    path = get_settings().storage_path / stored
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    profile = None
    profile_status = "ready"
    profile_error = None
    if extension in {"xlsx", "csv"}:
        try:
            profile = {"sheets": [{"name": sheet.name, "profile": profile_frame(sheet.frame), "warnings": sheet.warnings} for sheet in load_tables(str(path))]}
        except Exception as exc:
            profile_status = "failed"
            profile_error = str(exc)
    row = UploadedFile(
        organisation_id=context.organisation.id,
        user_id=context.user.id,
        filename=Path(file.filename or f"upload.{extension}").name,
        stored_name=stored,
        content_type=file.content_type or "application/octet-stream",
        extension=extension,
        size_bytes=len(content),
        checksum_sha256=hashlib.sha256(content).hexdigest(),
        tags=[tag.strip() for tag in tags.split(",") if tag.strip()],
        profile_status=profile_status,
        profile=profile,
        profile_error=profile_error,
    )
    context.db.add(row)
    context.db.flush()
    log_event(context.db, context.organisation.id, "file.uploaded", row.filename)
    return {"id": row.id, "filename": row.filename, "extension": row.extension, "size_bytes": row.size_bytes, "tags": row.tags, "profile_status": row.profile_status, "profile_error": row.profile_error}


@router.get("/files")
def list_files(context: Context = Depends(require("files.read"))) -> list[dict]:
    rows = context.db.scalars(select(UploadedFile).where(UploadedFile.organisation_id == context.organisation.id).order_by(UploadedFile.created_at.desc())).all()
    return [
        {"id": row.id, "filename": row.filename, "extension": row.extension, "size_bytes": row.size_bytes, "tags": row.tags, "profile_status": row.profile_status, "profile": row.profile, "profile_error": row.profile_error, "created_at": iso(row.created_at)}
        for row in rows
    ]


@router.get("/files/{file_id}")
def get_file(file_id: str, context: Context = Depends(require("files.read"))) -> dict:
    row = context.db.get(UploadedFile, file_id)
    if row is None or row.organisation_id != context.organisation.id:
        raise HTTPException(status_code=404, detail="File not found.")
    return {"id": row.id, "filename": row.filename, "extension": row.extension, "size_bytes": row.size_bytes, "tags": row.tags, "profile_status": row.profile_status, "profile": row.profile, "profile_error": row.profile_error, "created_at": iso(row.created_at)}


@router.get("/files/{file_id}/download")
def download_file(file_id: str, context: Context = Depends(require("files.read"))):
    row = context.db.get(UploadedFile, file_id)
    if row is None or row.organisation_id != context.organisation.id:
        raise HTTPException(status_code=404, detail="File not found.")
    return FileResponse(resolve_storage(row.stored_name), filename=row.filename)


@router.post("/files/{file_id}/delete-request")
def request_delete(file_id: str, context: Context = Depends(require("files.write"))) -> dict:
    row = context.db.get(UploadedFile, file_id)
    if row is None or row.organisation_id != context.organisation.id:
        raise HTTPException(status_code=404, detail="File not found.")
    approval = ApprovalRequest(
        organisation_id=context.organisation.id,
        requested_by=context.user.id,
        requested_by_agent="orchestrator",
        action_type="files.delete",
        title=f"Delete {row.filename}",
        details={"file_id": row.id, "filename": row.filename},
        consequences="The file will be removed from this workspace. Generated reports that used it are not deleted.",
    )
    context.db.add(approval)
    context.db.flush()
    notify(context.db, context.organisation.id, context.user.id, "Deletion waiting for approval", row.filename, kind="approval", link="/approvals")
    return {"approval_id": approval.id, "status": approval.status}


@router.post("/files/ask")
def ask_files(body: AskIn, context: Context = Depends(require("tasks.create"))) -> dict:
    _owned_files(context.db, context.organisation.id, body.file_ids)
    task = Task(organisation_id=context.organisation.id, user_id=context.user.id, instruction=body.question.strip(), file_ids=body.file_ids, status="queued")
    context.db.add(task)
    context.db.flush()
    return task_payload(context.db, task)


@router.get("/documents")
def documents(context: Context = Depends(require("reports.read"))) -> list[dict]:
    rows = context.db.scalars(select(GeneratedDocument).where(GeneratedDocument.organisation_id == context.organisation.id).order_by(GeneratedDocument.created_at.desc()).limit(100)).all()
    return [{"id": row.id, "filename": row.filename, "kind": row.kind, "task_id": row.task_id, "created_by_agent": row.created_by_agent, "size_bytes": row.size_bytes, "created_at": iso(row.created_at)} for row in rows]


@router.get("/documents/{document_id}/download")
def download_document(document_id: str, context: Context = Depends(require("reports.read"))):
    row = context.db.get(GeneratedDocument, document_id)
    if row is None or row.organisation_id != context.organisation.id:
        raise HTTPException(status_code=404, detail="Document not found.")
    return FileResponse(resolve_storage(row.stored_name), filename=row.filename)


@router.get("/workflows")
def workflows(context: Context = Depends(require("tasks.read"))) -> list[dict]:
    rows = context.db.scalars(select(Workflow).where(Workflow.organisation_id == context.organisation.id).order_by(Workflow.is_template.desc(), Workflow.name)).all()
    return [
        {"id": row.id, "name": row.name, "description": row.description, "trigger_type": row.trigger_type, "cron": row.cron, "timezone": row.timezone, "definition": row.definition, "is_template": row.is_template, "enabled": row.enabled, "last_run_at": iso(row.last_run_at)}
        for row in rows
    ]


@router.post("/workflows")
def create_workflow(body: WorkflowIn, context: Context = Depends(require("workflows.manage"))) -> dict:
    if body.trigger_type not in {"manual", "schedule"}:
        raise HTTPException(status_code=400, detail="Trigger must be manual or schedule.")
    if body.trigger_type == "schedule" and not body.cron:
        raise HTTPException(status_code=400, detail="A schedule needs a cron expression.")
    row = Workflow(organisation_id=context.organisation.id, name=body.name.strip(), description=body.description, trigger_type=body.trigger_type, cron=body.cron, timezone=body.timezone or "UTC", definition=body.definition, enabled=body.enabled and body.trigger_type == "schedule", created_by=context.user.id)
    context.db.add(row)
    context.db.flush()
    return {"id": row.id}


@router.patch("/workflows/{workflow_id}")
def update_workflow(workflow_id: str, body: WorkflowIn, context: Context = Depends(require("workflows.manage"))) -> dict:
    row = context.db.get(Workflow, workflow_id)
    if row is None or row.organisation_id != context.organisation.id or row.is_template:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    row.name = body.name.strip()
    row.description = body.description
    row.trigger_type = body.trigger_type
    row.cron = body.cron
    row.timezone = body.timezone or "UTC"
    row.definition = body.definition
    row.enabled = body.enabled and not row.is_template
    return {"id": row.id, "enabled": row.enabled}


@router.post("/workflows/{workflow_id}/clone")
def clone_workflow(workflow_id: str, context: Context = Depends(require("workflows.manage"))) -> dict:
    source = context.db.get(Workflow, workflow_id)
    if source is None or source.organisation_id != context.organisation.id:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    row = Workflow(organisation_id=context.organisation.id, name=source.name, description=source.description, trigger_type=source.trigger_type, cron=source.cron, timezone=source.timezone, definition=source.definition, is_template=False, enabled=False, created_by=context.user.id)
    context.db.add(row)
    context.db.flush()
    return {"id": row.id}


@router.post("/workflows/{workflow_id}/run")
def run_workflow(workflow_id: str, context: Context = Depends(require("workflows.manage"))) -> dict:
    workflow = context.db.get(Workflow, workflow_id)
    if workflow is None or workflow.organisation_id != context.organisation.id:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    if workflow.is_template:
        raise HTTPException(status_code=400, detail="Use the template to create a workflow before running it.")
    execution = WorkflowExecution(organisation_id=context.organisation.id, workflow_id=workflow.id, triggered_by=context.user.id, trigger="manual", status="queued")
    context.db.add(execution)
    context.db.flush()
    log_event(context.db, context.organisation.id, "workflow.queued", workflow.name, workflow_execution_id=execution.id)
    return {"id": execution.id, "status": execution.status}


@router.get("/workflow-executions/{execution_id}")
def get_execution(execution_id: str, context: Context = Depends(require("tasks.read"))) -> dict:
    row = context.db.get(WorkflowExecution, execution_id)
    if row is None or row.organisation_id != context.organisation.id:
        raise HTTPException(status_code=404, detail="Execution not found.")
    return {"id": row.id, "workflow_id": row.workflow_id, "status": row.status, "trigger": row.trigger, "error": row.error, "node_results": row.node_results, "started_at": iso(row.started_at), "completed_at": iso(row.completed_at)}


@router.get("/approvals")
def approvals(context: Context = Depends(require("tasks.read")), status: str | None = None) -> list[dict]:
    statement = select(ApprovalRequest).where(ApprovalRequest.organisation_id == context.organisation.id).order_by(ApprovalRequest.created_at.desc()).limit(100)
    if status:
        statement = select(ApprovalRequest).where(ApprovalRequest.organisation_id == context.organisation.id, ApprovalRequest.status == status).order_by(ApprovalRequest.created_at.desc()).limit(100)
    rows = context.db.scalars(statement).all()
    return [
        {"id": row.id, "action_type": row.action_type, "title": row.title, "details": row.details, "consequences": row.consequences, "status": row.status, "requested_by_agent": row.requested_by_agent, "requested_by": row.requested_by, "task_id": row.task_id, "self_approved": row.self_approved, "decision_note": row.decision_note, "created_at": iso(row.created_at), "decided_at": iso(row.decided_at)}
        for row in rows
    ]


def _other_approver_exists(context: Context) -> bool:
    memberships = context.db.scalars(select(Membership).where(Membership.organisation_id == context.organisation.id)).all()
    for membership in memberships:
        if membership.user_id == context.user.id:
            continue
        keys = {link.permission.key for link in membership.role.permissions if link.permission is not None}
        if "approvals.decide" in keys:
            return True
    return False


@router.post("/approvals/{approval_id}/decide")
def decide(approval_id: str, body: DecisionIn, context: Context = Depends(require("approvals.decide"))) -> dict:
    if body.decision not in {"approved", "rejected"}:
        raise HTTPException(status_code=400, detail="Decision must be approved or rejected.")
    approval = context.db.get(ApprovalRequest, approval_id)
    if approval is None or approval.organisation_id != context.organisation.id:
        raise HTTPException(status_code=404, detail="Approval not found.")
    if approval.status != "pending":
        raise HTTPException(status_code=409, detail="This request has already been decided.")
    if approval.requested_by == context.user.id and _other_approver_exists(context):
        raise HTTPException(status_code=403, detail="Another approver has to decide this request.")
    approval.status = body.decision
    approval.decided_by = context.user.id
    approval.decided_at = utcnow()
    approval.decision_note = body.note[:2000]
    approval.edited_payload = body.edited_payload
    approval.self_approved = approval.requested_by == context.user.id
    if body.decision == "approved" and approval.action_type == "files.delete":
        file_id = (approval.details or {}).get("file_id")
        uploaded = context.db.get(UploadedFile, file_id) if file_id else None
        if uploaded is None or uploaded.organisation_id != context.organisation.id:
            raise HTTPException(status_code=404, detail="The file is no longer available.")
        path = resolve_storage(uploaded.stored_name)
        path.unlink(missing_ok=True)
        context.db.delete(uploaded)
    if body.decision == "approved" and approval.task_id:
        task = context.db.get(Task, approval.task_id)
        if task and task.organisation_id == context.organisation.id:
            task.status = "queued"
            task.started_at = None
            task.completed_at = None
            task.error = None
            if approval.subtask_id:
                subtask = context.db.get(Subtask, approval.subtask_id)
                if subtask and subtask.status == "awaiting_approval":
                    subtask.status = "pending"
                    subtask.error = None
                    subtask.completed_at = None
    if body.decision == "approved" and approval.workflow_execution_id:
        execution = context.db.get(WorkflowExecution, approval.workflow_execution_id)
        if execution and execution.organisation_id == context.organisation.id:
            execution.status = "queued"
            execution.completed_at = None
            execution.error = None
    if body.decision == "rejected" and approval.subtask_id:
        subtask = context.db.get(Subtask, approval.subtask_id)
        task = context.db.get(Task, approval.task_id) if approval.task_id else None
        if subtask is not None:
            subtask.status = "failed"
            subtask.error = "The action was rejected."
        if task is not None and task.status == "awaiting_approval":
            task.status = "queued"
            task.started_at = None
    log_event(context.db, context.organisation.id, "approval.decided", f"{approval.title}: {body.decision}.", task_id=approval.task_id, level="info")
    return {"id": approval.id, "status": approval.status, "self_approved": approval.self_approved}


@router.get("/memory")
def list_memory(context: Context = Depends(require("tasks.read"))) -> list[dict]:
    rows = context.db.scalars(select(Memory).where(Memory.organisation_id == context.organisation.id).order_by(Memory.scope, Memory.key)).all()
    visible = []
    for row in rows:
        if row.scope == "user" and row.user_id != context.user.id and "memory.manage" not in context.permissions:
            continue
        visible.append({"id": row.id, "scope": row.scope, "key": row.key, "content": row.content, "agent_slug": row.agent_slug, "user_id": row.user_id, "updated_at": iso(row.updated_at)})
    return visible


@router.post("/memory")
def upsert_memory(body: MemoryIn, context: Context = Depends(get_context)) -> dict:
    if body.scope not in {"organisation", "user", "agent"}:
        raise HTTPException(status_code=400, detail="Scope must be organisation, user, or agent.")
    if body.scope != "user" and "memory.manage" not in context.permissions:
        raise HTTPException(status_code=403, detail="You do not have permission to edit that memory.")
    if body.scope == "agent" and not body.agent_slug:
        raise HTTPException(status_code=400, detail="Agent memory needs an employee.")
    statement = select(Memory).where(Memory.organisation_id == context.organisation.id, Memory.scope == body.scope, Memory.key == body.key)
    if body.scope == "user":
        statement = statement.where(Memory.user_id == context.user.id)
    if body.scope == "agent":
        statement = statement.where(Memory.agent_slug == body.agent_slug)
    row = context.db.scalar(statement)
    if row is None:
        row = Memory(organisation_id=context.organisation.id, scope=body.scope, key=body.key.strip(), user_id=context.user.id if body.scope == "user" else None, agent_slug=body.agent_slug, created_by=context.user.id)
        context.db.add(row)
    row.content = body.content
    context.db.flush()
    return {"id": row.id}


@router.delete("/memory/{memory_id}")
def delete_memory(memory_id: str, context: Context = Depends(get_context)) -> dict:
    row = context.db.get(Memory, memory_id)
    if row is None or row.organisation_id != context.organisation.id:
        raise HTTPException(status_code=404, detail="Memory not found.")
    if row.scope == "user" and row.user_id != context.user.id and "memory.manage" not in context.permissions:
        raise HTTPException(status_code=403, detail="You do not have permission to delete that memory.")
    if row.scope != "user" and "memory.manage" not in context.permissions:
        raise HTTPException(status_code=403, detail="You do not have permission to delete that memory.")
    context.db.delete(row)
    return {"ok": True}


@router.get("/analytics/overview")
def overview(context: Context = Depends(require("tasks.read"))) -> dict:
    tasks = context.db.scalars(select(Task).where(Task.organisation_id == context.organisation.id)).all()
    subtasks = context.db.scalars(select(Subtask).where(Subtask.organisation_id == context.organisation.id)).all()
    employees = {employee.slug: employee for employee in context.db.scalars(select(AIEmployee).where(AIEmployee.organisation_id == context.organisation.id)).all()}
    durations = []
    for task in tasks:
        if task.started_at and task.completed_at and task.status in {"completed", "completed_with_exceptions", "failed"}:
            started = task.started_at if task.started_at.tzinfo else task.started_at.replace(tzinfo=timezone.utc)
            completed = task.completed_at if task.completed_at.tzinfo else task.completed_at.replace(tzinfo=timezone.utc)
            durations.append((completed - started).total_seconds())
    departments: dict[str, int] = {}
    utilisation = []
    for slug, employee in employees.items():
        owned = [subtask for subtask in subtasks if subtask.agent_slug == slug]
        departments[employee.department] = departments.get(employee.department, 0) + len(owned)
        times = [subtask.execution_ms for subtask in owned if subtask.execution_ms]
        utilisation.append(
            {
                "slug": slug,
                "name": employee.name,
                "department": employee.department,
                "assigned": len(owned),
                "succeeded": sum(1 for subtask in owned if subtask.status == "completed"),
                "failed": sum(1 for subtask in owned if subtask.status == "failed"),
                "average_seconds": round(sum(times) / len(times) / 1000, 2) if times else None,
            }
        )
    recent = sorted(tasks, key=lambda task: task.created_at, reverse=True)[:8]
    return {
        "tasks_completed": sum(1 for task in tasks if task.status in {"completed", "completed_with_exceptions"}),
        "tasks_running": sum(1 for task in tasks if task.status in {"queued", "running"}),
        "tasks_failed": sum(1 for task in tasks if task.status == "failed"),
        "tasks_awaiting_approval": sum(1 for task in tasks if task.status == "awaiting_approval"),
        "average_execution_seconds": round(sum(durations) / len(durations), 2) if durations else None,
        "pending_approvals": context.db.query(ApprovalRequest).filter_by(organisation_id=context.organisation.id, status="pending").count(),
        "department_activity": [{"department": name, "subtasks": count} for name, count in sorted(departments.items())],
        "agent_utilisation": utilisation,
        "recent_tasks": [{"id": task.id, "instruction": task.instruction, "status": task.status, "created_at": iso(task.created_at)} for task in recent],
    }


@router.get("/logs")
def logs(context: Context = Depends(require("tasks.read")), limit: int = 100) -> list[dict]:
    rows = context.db.scalars(select(ExecutionLog).where(ExecutionLog.organisation_id == context.organisation.id).order_by(ExecutionLog.created_at.desc()).limit(min(limit, 300))).all()
    return [{"id": row.id, "level": row.level, "event": row.event, "message": row.message, "task_id": row.task_id, "created_at": iso(row.created_at)} for row in rows]


@router.get("/notifications")
def notifications(context: Context = Depends(get_context)) -> list[dict]:
    rows = context.db.scalars(select(Notification).where(Notification.organisation_id == context.organisation.id, Notification.user_id == context.user.id).order_by(Notification.created_at.desc()).limit(30)).all()
    return [{"id": row.id, "title": row.title, "body": row.body, "kind": row.kind, "link": row.link, "read_at": iso(row.read_at), "created_at": iso(row.created_at)} for row in rows]


@router.post("/notifications/{notification_id}/read")
def read_notification(notification_id: str, context: Context = Depends(get_context)) -> dict:
    row = context.db.get(Notification, notification_id)
    if row is None or row.user_id != context.user.id:
        raise HTTPException(status_code=404, detail="Notification not found.")
    row.read_at = utcnow()
    return {"ok": True}


@router.get("/integrations")
def integrations(context: Context = Depends(require("tasks.read"))) -> list[dict]:
    rows = {row.provider: row for row in context.db.scalars(select(Integration).where(Integration.organisation_id == context.organisation.id)).all()}
    payload = []
    for item in CATALOG:
        row = rows.get(item["provider"])
        missing = missing_env(item["provider"])
        if item["provider"] == "web_search":
            status = "configured" if not missing else "best_effort"
        elif row is not None and row.status == "connected":
            status = "connected"
        elif missing:
            status = "not_configured"
        else:
            status = "disconnected"
        payload.append(
            {
                "provider": item["provider"],
                "name": item["name"],
                "group": item["group"],
                "capabilities": item["capabilities"],
                "status": status,
                "missing": missing,
                "scopes": row.scopes if row else [],
                "account": row.account_email if row else None,
                "last_sync_at": iso(row.last_sync_at) if row else None,
                "last_error": row.last_error if row else None,
                "target": (row.config or {}).get("target") if row else None,
            }
        )
    return payload


@router.post("/integrations/{provider}/connect")
def connect(provider: str, context: Context = Depends(require("integrations.manage"))) -> dict:
    if provider not in {"google", "microsoft", "slack"}:
        raise HTTPException(status_code=404, detail="That integration does not use OAuth.")
    try:
        url = authorization_url(provider, create_oauth_state(context.user.id, context.organisation.id, provider))
    except ConfigurationError as exc:
        raise HTTPException(status_code=409, detail={"code": "configuration_required", "message": str(exc), "missing": exc.missing}) from exc
    return {"authorization_url": url}


def _oauth_callback(provider: str, code: str | None, state: str | None, error: str | None, db: Session):
    settings = get_settings()
    if error or not code or not state:
        return RedirectResponse(f"{settings.frontend_origin}/integrations?error=oauth_denied")
    try:
        payload = decode_jwt(state)
    except jwt.PyJWTError:
        return RedirectResponse(f"{settings.frontend_origin}/integrations?error=oauth_state")
    if payload.get("type") != "oauth_state" or payload.get("provider") != provider:
        return RedirectResponse(f"{settings.frontend_origin}/integrations?error=oauth_state")
    try:
        save_oauth(db, payload["org"], provider, code)
    except Exception:
        return RedirectResponse(f"{settings.frontend_origin}/integrations?error=oauth_exchange")
    return RedirectResponse(f"{settings.frontend_origin}/integrations?connected={provider}")


@router.get("/integrations/google/callback")
def google_callback(code: str | None = None, state: str | None = None, error: str | None = None, db: Session = Depends(get_db)):
    return _oauth_callback("google", code, state, error, db)


@router.get("/integrations/microsoft/callback")
def microsoft_callback(code: str | None = None, state: str | None = None, error: str | None = None, db: Session = Depends(get_db)):
    return _oauth_callback("microsoft", code, state, error, db)


@router.get("/integrations/slack/callback")
def slack_callback(code: str | None = None, state: str | None = None, error: str | None = None, db: Session = Depends(get_db)):
    return _oauth_callback("slack", code, state, error, db)


@router.post("/integrations/{provider}/disconnect")
def disconnect_integration(provider: str, context: Context = Depends(require("integrations.manage"))) -> dict:
    disconnect(context.db, context.organisation.id, provider)
    log_event(context.db, context.organisation.id, "integration.disconnected", provider)
    return {"ok": True}


@router.post("/integrations/postgresql")
def connect_database(body: DatabaseIn, context: Context = Depends(require("integrations.manage"))) -> dict:
    try:
        row = save_database(context.db, context.organisation.id, body.connection_url.strip())
    except ConfigurationError as exc:
        raise HTTPException(status_code=409, detail={"code": "configuration_required", "message": str(exc), "missing": exc.missing}) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"The database could not be reached: {exc}") from exc
    return {"status": row.status, "target": public_database_target(body.connection_url)}


@router.post("/integrations/postgresql/query")
def query_database(body: QueryIn, context: Context = Depends(require("integrations.manage"))) -> dict:
    try:
        assert_safe_select(body.sql)
        rows = run_saved_query(context.db, context.organisation.id, body.sql)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ConfigurationError as exc:
        raise HTTPException(status_code=409, detail={"code": "configuration_required", "message": str(exc), "missing": exc.missing}) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"The query failed: {exc}") from exc
    return {"rows": rows[:500], "row_count": len(rows)}


@router.get("/email/messages")
def email_messages(context: Context = Depends(require("email.read"))) -> dict:
    try:
        messages, provider = list_messages(context.db, context.organisation.id)
        return {"connected": True, "source": provider, "messages": messages}
    except ConfigurationError as exc:
        imported = []
        rows = context.db.scalars(select(UploadedFile).where(UploadedFile.organisation_id == context.organisation.id, UploadedFile.extension == "eml")).all()
        for row in rows:
            try:
                imported.append(parse_eml(str(resolve_storage(row.stored_name))))
            except Exception:
                continue
        return {"connected": False, "source": "imported files", "messages": imported, "detail": str(exc), "missing": exc.missing}


@router.get("/members")
def members(context: Context = Depends(require("tasks.read"))) -> list[dict]:
    rows = context.db.scalars(select(Membership).where(Membership.organisation_id == context.organisation.id)).all()
    return [{"user_id": row.user_id, "email": row.user.email, "full_name": row.user.full_name, "role": row.role.name} for row in rows]


@router.post("/members")
def add_member(body: MemberIn, context: Context = Depends(require("members.manage"))) -> dict:
    if body.role not in {"admin", "manager", "analyst", "member"}:
        raise HTTPException(status_code=400, detail="Choose admin, manager, analyst, or member.")
    role = context.db.scalar(select(Role).where(Role.organisation_id.is_(None), Role.name == body.role))
    user = context.db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None:
        problem = validate_password_strength(body.password or "")
        if problem:
            raise HTTPException(status_code=400, detail=problem)
        user = User(email=body.email.lower(), full_name=body.full_name.strip(), password_hash=hash_password(body.password or ""))
        context.db.add(user)
        context.db.flush()
    existing = context.db.scalar(select(Membership).where(Membership.organisation_id == context.organisation.id, Membership.user_id == user.id))
    if existing is not None:
        existing.role_id = role.id
    else:
        context.db.add(Membership(organisation_id=context.organisation.id, user_id=user.id, role_id=role.id))
    return {"user_id": user.id, "role": body.role}


@router.patch("/organisation")
def update_organisation(body: OrgIn, context: Context = Depends(require("settings.manage"))) -> dict:
    context.organisation.name = body.name.strip()
    return {"id": context.organisation.id, "name": context.organisation.name}
