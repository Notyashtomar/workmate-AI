"""Project status calculations. Risk labels are rule results, not predictions."""

from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from app.services.result import blank_result, fail, metric, table
from app.services.tabular import detect_roles, load_tables

CLOSED = {"completed", "done", "cancelled", "canceled", "closed"}


def _parse_date(value: object) -> date | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text or text.lower() == "nan":
        return None
    for parser in (
        lambda raw: datetime.fromisoformat(raw.replace("Z", "+00:00")).date(),
        lambda raw: datetime.strptime(raw[:10], "%Y-%m-%d").date(),
        lambda raw: datetime.strptime(raw[:10], "%d/%m/%Y").date(),
    ):
        try:
            return parser(text)
        except ValueError:
            continue
    parsed = pd.to_datetime(text, errors="coerce", dayfirst=False)
    if pd.isna(parsed):
        return None
    return parsed.date()


def analyse_projects(paths: list[str], as_of: date | None = None) -> dict:
    as_of = as_of or date.today()
    frames = []
    for path in paths:
        try:
            frames.extend(load_tables(path))
        except Exception:
            continue
    if not frames:
        return fail("Project status", "No project tracker was attached.")
    sheet = max(frames, key=lambda item: len(item.frame))
    frame = sheet.frame
    roles = detect_roles([str(column) for column in frame.columns])
    if "due" not in roles or "status" not in roles:
        return fail(
            "Project status",
            "The tracker needs a due date and a status column. Columns were: " + ", ".join(map(str, frame.columns)) + ".",
        )
    task_column = "task" if "task" in frame.columns else roles.get("description", frame.columns[0])
    project_column = "project" if "project" in frame.columns else None
    rows = []
    for _, record in frame.iterrows():
        status = str(record[roles["status"]]).strip()
        due = _parse_date(record[roles["due"]])
        progress = None
        if "progress" in roles:
            progress = pd.to_numeric(record[roles["progress"]], errors="coerce")
            progress = None if pd.isna(progress) else float(progress)
        owner = "" if "owner" not in roles else str(record[roles["owner"]] or "").strip()
        if owner.lower() == "nan":
            owner = ""
        blocked = str(record.get("blocked", "")).strip().lower() in {"yes", "true", "blocked"} or status.lower() == "blocked"
        closed = status.lower() in CLOSED or (progress is not None and progress >= 100)
        overdue = bool(due and due < as_of and not closed)
        due_soon = bool(due and 0 <= (due - as_of).days <= 7 and not closed and (progress is None or progress < 50))
        risks = []
        if overdue and str(record.get(roles.get("priority", ""), "")).lower() == "high":
            risks.append("Overdue high-priority task")
        elif overdue:
            risks.append("Overdue task")
        if blocked:
            risks.append("Marked blocked")
        if due_soon:
            risks.append("Due within 7 days and under 50 percent complete")
        if not owner and not closed:
            risks.append("No owner")
        rows.append(
            {
                "project": "" if not project_column else record[project_column],
                "task": record[task_column],
                "owner": owner or "Unassigned",
                "status": status,
                "due_date": due.isoformat() if due else None,
                "percent_complete": progress,
                "overdue": overdue,
                "risk_rules": "; ".join(risks),
            }
        )
    total = len(rows)
    completed = sum(1 for row in rows if str(row["status"]).lower() in CLOSED or (row["percent_complete"] or 0) >= 100)
    overdue_rows = [row for row in rows if row["overdue"]]
    risk_rows = [row for row in rows if row["risk_rules"]]
    average = [row["percent_complete"] for row in rows if row["percent_complete"] is not None]
    completion_by_count = round(completed / total * 100, 2) if total else 0
    completion_by_progress = round(sum(average) / len(average), 2) if average else None
    result = blank_result("Project status")
    result["narrative"] = (
        f"As of {as_of.isoformat()}, {len(overdue_rows)} of {total} tasks are overdue. "
        f"Completion by closed tasks is {completion_by_count}%."
    )
    result["metrics"] = [
        metric("Tasks", total),
        metric("Closed", completed),
        metric("Overdue", len(overdue_rows)),
        metric("Completion by task count", completion_by_count, "%"),
    ]
    if completion_by_progress is not None:
        result["metrics"].append(metric("Average recorded progress", completion_by_progress, "%"))
    result["tables"] = [table("Overdue tasks", overdue_rows), table("Rule-based risks", risk_rows)]
    result["methodology"] = [
        f"The as-of date is {as_of.isoformat()}.",
        "A task is overdue when its due date is before that date and its status is not completed, done, cancelled, or closed.",
        "Risk labels are deterministic rules: overdue, blocked, due within 7 days while under 50 percent, or missing owner.",
        "These rules are not a prediction of delay.",
    ]
    result["signals"] = {
        "overdue_count": len(overdue_rows),
        "completion_by_task_count": completion_by_count,
        "as_of": as_of.isoformat(),
    }
    return result
