"""Foundation roles, organisation provisioning, and the local demonstration workspace."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from email.utils import format_datetime
from pathlib import Path

from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.registry import EMPLOYEES
from app.core.config import get_settings
from app.core.security import hash_password
from app.models import (
    AIEmployee,
    Membership,
    Memory,
    Organisation,
    Permission,
    Role,
    RolePermission,
    UploadedFile,
    User,
    Workflow,
    new_id,
)
from app.services.access import PERMISSIONS, ROLE_DESCRIPTIONS, ROLE_PERMISSIONS
from app.services.mis_engine import DEFAULT_KPIS
from app.services.sample_data import (
    attendance_rows,
    expense_rows,
    november_station_rows,
    october_station_rows,
    project_rows,
    sample_messages,
)
from app.services.tabular import load_tables, profile_frame


def ensure_foundation(db: Session) -> None:
    existing = {row.key: row for row in db.scalars(select(Permission)).all()}
    for key, description in PERMISSIONS.items():
        if key not in existing:
            db.add(Permission(key=key, description=description))
    db.flush()
    permissions = {row.key: row for row in db.scalars(select(Permission)).all()}
    for name, keys in ROLE_PERMISSIONS.items():
        role = db.scalar(select(Role).where(Role.organisation_id.is_(None), Role.name == name))
        if role is None:
            role = Role(name=name, description=ROLE_DESCRIPTIONS[name], is_system=True, organisation_id=None)
            db.add(role)
            db.flush()
        current = {link.permission_id for link in role.permissions}
        for key in keys:
            permission = permissions[key]
            if permission.id not in current:
                db.add(RolePermission(role_id=role.id, permission_id=permission.id))
        db.flush()
        db.expire(role, ["permissions"])


def _slug(name: str, db: Session) -> str:
    import re

    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "workspace"
    slug = base
    suffix = 2
    while db.scalar(select(Organisation).where(Organisation.slug == slug)):
        slug = f"{base}-{suffix}"
        suffix += 1
    return slug


def provision_organisation(db: Session, user: User, name: str) -> Organisation:
    organisation = Organisation(name=name, slug=_slug(name, db))
    db.add(organisation)
    db.flush()
    role = db.scalar(select(Role).where(Role.organisation_id.is_(None), Role.name == "owner"))
    db.add(Membership(organisation_id=organisation.id, user_id=user.id, role_id=role.id))
    for employee in EMPLOYEES:
        db.add(AIEmployee(organisation_id=organisation.id, **employee))
    db.add(
        Memory(
            organisation_id=organisation.id,
            scope="organisation",
            key="kpi.definitions",
            content=json.dumps(DEFAULT_KPIS),
            created_by=user.id,
        )
    )
    db.add(Memory(organisation_id=organisation.id, scope="organisation", key="mis.primary_metric", content="flights_handled", created_by=user.id))
    db.add(Memory(organisation_id=organisation.id, scope="organisation", key="reports.header", content=name, created_by=user.id))
    _seed_templates(db, organisation.id, user.id)
    return organisation


def _seed_templates(db: Session, organisation_id: str, user_id: str) -> None:
    templates = [
        (
            "Monthly MIS report",
            "Select operational files, calculate KPIs, review the figures, and write the management summary.",
            "0 7 1 * *",
            _linear(["files", "mis", "review", "summary"], ["operations"]),
        ),
        (
            "Monthly expense close",
            "Categorise expenses, review unusual spend, and write the finance summary.",
            "0 8 1 * *",
            _linear(["files", "finance", "review", "summary"], ["finance"]),
        ),
        (
            "Weekly project status",
            "Read the project tracker and write the weekly status pack.",
            "0 8 * * 1",
            _linear(["files", "project", "summary"], ["projects"]),
        ),
    ]
    for name, description, cron, definition in templates:
        if db.scalar(select(Workflow).where(Workflow.organisation_id == organisation_id, Workflow.name == name, Workflow.is_template.is_(True))):
            continue
        db.add(
            Workflow(
                organisation_id=organisation_id,
                name=name,
                description=description,
                trigger_type="schedule",
                cron=cron,
                timezone="UTC",
                definition=definition,
                is_template=True,
                enabled=False,
                created_by=user_id,
            )
        )


def _node(node_id: str, node_type: str, label: str, extra: dict | None = None, y: int = 0) -> dict:
    data = {"label": label}
    if extra:
        data.update(extra)
    return {"id": node_id, "type": node_type, "position": {"x": 80, "y": y}, "data": data}


def _linear(kinds: list[str], tags: list[str]) -> dict:
    catalogue = {
        "files": ("files", "Retrieve files", {"tags": tags}),
        "mis": ("tool", "Calculate operational KPIs", {"tool": "mis.operational_report", "agent": "mis", "max_retries": 1}),
        "finance": ("tool", "Analyse expenses", {"tool": "finance.analyse_expenses", "agent": "finance", "max_retries": 1}),
        "project": ("tool", "Project status", {"tool": "project.status_report", "agent": "project", "max_retries": 1}),
        "review": ("tool", "Review the figures", {"tool": "analyst.review", "agent": "analyst", "max_retries": 0}),
        "summary": ("tool", "Management summary", {"tool": "manager.consolidate", "agent": "orchestrator", "max_retries": 0}),
    }
    nodes = [_node("trigger", "trigger", "Schedule", y=0)]
    edges = []
    previous = "trigger"
    for index, kind in enumerate(kinds, start=1):
        node_type, label, extra = catalogue[kind]
        node_id = kind if kind != "files" else "files"
        nodes.append(_node(node_id, node_type, label, extra, y=index * 120))
        edges.append({"id": f"e{index}", "source": previous, "target": node_id, "when": "always"})
        previous = node_id
    return {"nodes": nodes, "edges": edges}


def _workbook(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    sheet = workbook.active
    headers = list(rows[0].keys())
    sheet.append(headers)
    for row in rows:
        sheet.append([row[header] for header in headers])
    workbook.save(path)


def _store_upload(db: Session, organisation_id: str, user_id: str, filename: str, relative: str, tags: list[str]) -> None:
    settings = get_settings()
    path = settings.storage_path / relative
    content = path.read_bytes()
    profile = {"sheets": []}
    error = None
    status = "ready"
    try:
        if path.suffix.lower() in {".xlsx", ".csv"}:
            for sheet in load_tables(str(path)):
                profile["sheets"].append({"name": sheet.name, "profile": profile_frame(sheet.frame), "warnings": sheet.warnings})
    except Exception as exc:
        status = "failed"
        error = str(exc)
    db.add(
        UploadedFile(
            organisation_id=organisation_id,
            user_id=user_id,
            filename=filename,
            stored_name=relative.replace("\\", "/"),
            content_type="application/octet-stream",
            extension=path.suffix.lower().lstrip("."),
            size_bytes=path.stat().st_size,
            checksum_sha256=hashlib.sha256(content).hexdigest(),
            tags=tags,
            profile_status=status,
            profile=profile,
            profile_error=error,
        )
    )


def seed_demo(db: Session) -> None:
    if db.scalar(select(User).limit(1)):
        return
    settings = get_settings()
    password = hash_password(settings.demo_user_password)
    owner = User(email="demo@workmate.ai", full_name="Asha Menon", password_hash=password)
    manager = User(email="manager@workmate.ai", full_name="Vikram Rao", password_hash=password)
    analyst = User(email="analyst@workmate.ai", full_name="Leela Nair", password_hash=password)
    db.add_all([owner, manager, analyst])
    db.flush()
    organisation = provision_organisation(db, owner, "Helios Aviation Group")
    manager_role = db.scalar(select(Role).where(Role.organisation_id.is_(None), Role.name == "manager"))
    analyst_role = db.scalar(select(Role).where(Role.organisation_id.is_(None), Role.name == "analyst"))
    db.add(Membership(organisation_id=organisation.id, user_id=manager.id, role_id=manager_role.id))
    db.add(Membership(organisation_id=organisation.id, user_id=analyst.id, role_id=analyst_role.id))
    db.add(
        Memory(
            organisation_id=organisation.id,
            scope="organisation",
            key="organisation.reporting_manager_email",
            content="manager@workmate.ai",
            created_by=owner.id,
        )
    )
    root = settings.storage_path / organisation.id / "uploads"
    samples = {
        "station-operations-october-2026.xlsx": (october_station_rows(), ["operations"]),
        "station-operations-november-2026.xlsx": (november_station_rows(), ["operations"]),
        "expenses-october-november-2026.xlsx": (expense_rows(), ["finance"]),
        "project-tracker.xlsx": (project_rows(date.today()), ["projects"]),
        "attendance-november-2026.xlsx": (attendance_rows(), ["hr"]),
    }
    for filename, (rows, tags) in samples.items():
        relative = f"{organisation.id}/uploads/{new_id()}-{filename}"
        _workbook(settings.storage_path / relative, rows)
        _store_upload(db, organisation.id, owner.id, filename, relative, tags)
    for message in sample_messages():
        filename = f"{message['message_id']}.eml"
        relative = f"{organisation.id}/uploads/{new_id()}-{filename}"
        path = settings.storage_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "\n".join(
                [
                    f"From: {message['from']}",
                    f"To: {message['to']}",
                    f"Subject: {message['subject']}",
                    f"Date: {message['date']}",
                    f"Message-ID: <{message['message_id']}@workmate.local>",
                    "Content-Type: text/plain; charset=utf-8",
                    "",
                    message["body"],
                    "",
                ]
            ),
            encoding="utf-8",
        )
        _store_upload(db, organisation.id, owner.id, filename, relative, ["email"])
    _ = root
    _ = format_datetime
