"""Attendance and workforce summaries. Personal columns are withheld by default."""

from __future__ import annotations

from collections import defaultdict

import pandas as pd

from app.services.result import bar_chart, blank_result, fail, metric, table
from app.services.tabular import detect_roles, load_tables

PII_TOKENS = ("full_name", "first_name", "last_name", "email", "phone", "mobile", "address", "dob", "birth", "aadhaar", "pan", "salary")


def _withhold_pii(frame: pd.DataFrame, allow_pii: bool) -> tuple[pd.DataFrame, list[str]]:
    if allow_pii:
        return frame, []
    dropped = []
    keep = []
    for column in frame.columns:
        if any(token in str(column) for token in PII_TOKENS):
            dropped.append(str(column))
        else:
            keep.append(column)
    note = []
    if dropped:
        note.append("Personal columns were withheld: " + ", ".join(dropped) + ". The hr.pii.read permission is required to include them.")
    return frame[keep], note


def analyse_attendance(paths: list[str], *, allow_pii: bool = False) -> dict:
    frames = []
    warnings = []
    for path in paths:
        try:
            frames.extend(load_tables(path))
        except Exception as exc:
            warnings.append(str(exc))
    if not frames:
        return fail("Attendance report", "No attendance table was attached.")
    sheet = max(frames, key=lambda item: len(item.frame))
    frame, notes = _withhold_pii(sheet.frame, allow_pii)
    roles = detect_roles([str(column) for column in frame.columns])
    if "entity" not in roles or "status" not in roles:
        return fail(
            "Attendance report",
            "The table needs an employee identifier and a status column. Columns were: " + ", ".join(map(str, frame.columns)) + ".",
        )
    employee = roles["entity"]
    status_column = roles["status"]
    department = roles.get("entity") if "department" in frame.columns else None
    if "department" in frame.columns:
        department = "department"
    work = frame.copy()
    work["_status"] = work[status_column].astype(str).str.strip().str.lower()
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    departments: dict[str, str] = {}
    for _, record in work.iterrows():
        person = str(record[employee])
        counts[person][record["_status"]] += 1
        if department:
            departments[person] = str(record[department])
    irregularities = []
    for person, status_counts in counts.items():
        absent = status_counts.get("absent", 0)
        late = status_counts.get("late", 0)
        reasons = []
        if absent >= 3:
            reasons.append(f"{absent} absences")
        if late >= 3:
            reasons.append(f"{late} late marks")
        if reasons:
            irregularities.append(
                {
                    "employee_id": person,
                    "department": departments.get(person, ""),
                    "reason": ", ".join(reasons),
                    "absent": absent,
                    "late": late,
                    "leave": status_counts.get("leave", 0),
                    "present": status_counts.get("present", 0),
                }
            )
    department_rows = []
    if department:
        grouped: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for _, record in work.iterrows():
            grouped[str(record[department])][record["_status"]] += 1
        for name, status_counts in sorted(grouped.items()):
            total = sum(status_counts.values()) or 1
            department_rows.append(
                {
                    "department": name,
                    "records": sum(status_counts.values()),
                    "present": status_counts.get("present", 0),
                    "absent": status_counts.get("absent", 0),
                    "late": status_counts.get("late", 0),
                    "leave": status_counts.get("leave", 0),
                    "absence_rate_percent": round(status_counts.get("absent", 0) / total * 100, 2),
                }
            )
    result = blank_result("Attendance report")
    result["narrative"] = (
        f"Reviewed {work[employee].nunique()} employees. {len(irregularities)} matched the irregularity rules "
        "(3 or more absences, or 3 or more late marks)."
    )
    result["metrics"] = [
        metric("Employees", int(work[employee].nunique())),
        metric("Records", int(len(work))),
        metric("Irregularities", len(irregularities)),
    ]
    result["tables"] = [table("Irregularities", irregularities)]
    if department_rows:
        result["tables"].append(table("Department summary", department_rows))
        result["charts"] = [
            bar_chart(
                "Absence rate by department",
                [{"label": row["department"], "value": row["absence_rate_percent"], "series": "Absence rate"} for row in department_rows],
            )
        ]
    result["methodology"] = [
        "Statuses are lower-cased exact labels: present, absent, leave, late.",
        "An irregularity is an employee with at least 3 absences or at least 3 late marks in the supplied rows.",
        "Absence rate is absent records divided by all records in the department. It is not adjusted for an expected working calendar.",
    ]
    result["assumptions"] = notes + [
        "The file is treated as the complete attendance extract. Missing calendar days are not inferred."
    ]
    result["warnings"] = warnings
    result["signals"] = {"irregular_employees": [row["employee_id"] for row in irregularities]}
    return result
