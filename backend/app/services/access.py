"""Role catalogue. Enforcement happens in the API and again at tool execution."""

from __future__ import annotations

PERMISSIONS: dict[str, str] = {
    "tasks.create": "Create work for the AI workforce",
    "tasks.read": "View organisation tasks and results",
    "files.read": "Read files in the organisation",
    "files.write": "Upload files",
    "approvals.decide": "Approve or reject sensitive actions",
    "workflows.manage": "Create, edit, and run workflows",
    "employees.manage": "Pause employees and edit their instructions",
    "integrations.manage": "Connect and disconnect external systems",
    "memory.manage": "Edit organisation memory",
    "members.manage": "Add members and change roles",
    "settings.manage": "Update organisation settings",
    "hr.pii.read": "View personal employee fields",
    "email.read": "Read a connected mailbox",
    "reports.read": "Download generated reports",
}

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "owner": set(PERMISSIONS),
    "admin": set(PERMISSIONS),
    "manager": {
        "tasks.create",
        "tasks.read",
        "files.read",
        "files.write",
        "approvals.decide",
        "workflows.manage",
        "memory.manage",
        "email.read",
        "reports.read",
        "settings.manage",
    },
    "analyst": {
        "tasks.create",
        "tasks.read",
        "files.read",
        "files.write",
        "workflows.manage",
        "email.read",
        "reports.read",
    },
    "member": {
        "tasks.create",
        "tasks.read",
        "files.read",
        "files.write",
        "reports.read",
    },
}

ROLE_DESCRIPTIONS = {
    "owner": "Full control of the workspace.",
    "admin": "Full control of the workspace.",
    "manager": "Runs the workforce and decides approvals.",
    "analyst": "Creates work and reads results. Cannot approve external actions.",
    "member": "Creates work and reads shared results.",
}
