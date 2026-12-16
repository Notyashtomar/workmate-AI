"""Spreadsheet loading and column detection.

Formulas without a cached Excel value are left empty. They are never replaced
with zero, because that would invent a financial or operational result.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

SYNONYMS: dict[str, tuple[str, ...]] = {
    "entity": (
        "station",
        "station_code",
        "station_name",
        "airport",
        "branch",
        "location",
        "site",
        "department",
        "project",
        "employee_id",
        "emp_id",
        "employee",
    ),
    "period": ("month", "period", "year_month", "reporting_month", "fiscal_month"),
    "date": ("date", "txn_date", "transaction_date", "posting_date", "day"),
    "amount": ("amount", "expense", "spend", "cost", "debit", "value", "total", "inr"),
    "volume": ("flights_handled", "flight_volume", "flights", "movements", "volume", "quantity", "units"),
    "vendor": ("vendor", "supplier", "merchant", "payee", "paid_to"),
    "description": ("description", "narration", "details", "memo", "particulars", "narrative"),
    "status": ("status", "attendance", "state"),
    "owner": ("owner", "assignee", "assigned_to", "responsible"),
    "due": ("due_date", "deadline", "due"),
    "progress": ("percent_complete", "progress", "completion", "pct_complete", "percent"),
    "priority": ("priority",),
    "hours": ("hours", "staff_hours", "worked_hours", "hours_worked"),
    "category": ("category", "expense_category", "type"),
    "subject": ("subject", "title"),
    "sender": ("from", "sender", "from_email"),
}


@dataclass
class LoadedSheet:
    name: str
    frame: pd.DataFrame
    warnings: list[str] = field(default_factory=list)


def normalize_header(value: object) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
    return text or "column"


def detect_header_row(rows: list[list[object]]) -> int:
    best_index = 0
    best_score = -1
    for index, row in enumerate(rows[:8]):
        labels = [str(cell).strip() for cell in row if isinstance(cell, str) and str(cell).strip()]
        score = len(set(labels))
        if score > best_score:
            best_index = index
            best_score = score
    return best_index if best_score >= 2 else 0


def detect_roles(columns: list[str]) -> dict[str, str]:
    roles: dict[str, str] = {}
    used: set[str] = set()
    for role, synonyms in SYNONYMS.items():
        exact = next((column for column in columns if column in synonyms and column not in used), None)
        if exact:
            roles[role] = exact
            used.add(exact)
            continue
        contains = next(
            (
                column
                for column in columns
                if column not in used and any(len(synonym) >= 4 and synonym in column for synonym in synonyms)
            ),
            None,
        )
        if contains:
            roles[role] = contains
            used.add(contains)
    return roles


def _unique_headers(raw_headers: list[object]) -> list[str]:
    headers: list[str] = []
    seen: dict[str, int] = {}
    for raw in raw_headers:
        header = normalize_header(raw)
        count = seen.get(header, 0) + 1
        seen[header] = count
        headers.append(header if count == 1 else f"{header}_{count}")
    return headers


def _frame_from_rows(headers: list[str], body: list[list[object]]) -> pd.DataFrame:
    width = len(headers)
    records = []
    for row in body:
        padded = list(row[:width]) + [None] * max(0, width - len(row))
        if all(cell is None or str(cell).strip() == "" for cell in padded):
            continue
        records.append(dict(zip(headers, padded, strict=False)))
    frame = pd.DataFrame.from_records(records, columns=headers)
    return frame.dropna(axis=1, how="all")


def _read_xlsx(path: str) -> list[LoadedSheet]:
    formula_book = load_workbook(path, data_only=False, read_only=True)
    cached_book = load_workbook(path, data_only=True, read_only=True)
    loaded: list[LoadedSheet] = []
    try:
        for name in formula_book.sheetnames:
            formula_rows = list(formula_book[name].iter_rows(values_only=True))
            cached_rows = list(cached_book[name].iter_rows(values_only=True))
            warnings: list[str] = []
            merged: list[list[object]] = []
            uncached = 0
            for row_index, formula_row in enumerate(formula_rows):
                cached_row = cached_rows[row_index] if row_index < len(cached_rows) else ()
                merged_row: list[object] = []
                for column_index, value in enumerate(formula_row):
                    cached_value = cached_row[column_index] if column_index < len(cached_row) else None
                    if isinstance(value, str) and value.startswith("="):
                        if cached_value is None:
                            uncached += 1
                            merged_row.append(None)
                        else:
                            merged_row.append(cached_value)
                    else:
                        merged_row.append(value)
                merged.append(merged_row)
            if not any(any(cell is not None and str(cell).strip() for cell in row) for row in merged):
                continue
            if uncached:
                warnings.append(
                    f"Sheet '{name}' has {uncached} formula cells without cached values. "
                    "Those cells were left empty instead of being treated as zero."
                )
            header_index = detect_header_row(merged)
            headers = _unique_headers(list(merged[header_index]))
            frame = _frame_from_rows(headers, merged[header_index + 1 :])
            if frame.empty and not warnings:
                continue
            loaded.append(LoadedSheet(name=name, frame=frame, warnings=warnings))
    finally:
        formula_book.close()
        cached_book.close()
    return loaded


def _read_csv(path: str) -> list[LoadedSheet]:
    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            with open(path, newline="", encoding=encoding) as handle:
                sample = handle.read(4096)
                handle.seek(0)
                try:
                    dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
                except csv.Error:
                    dialect = csv.excel
                rows = list(csv.reader(handle, dialect))
            break
        except UnicodeError as exc:
            last_error = exc
    else:
        raise ValueError(f"The CSV file could not be read ({last_error}).")
    if not rows:
        return []
    header_index = detect_header_row(rows)
    headers = _unique_headers(rows[header_index])
    frame = _frame_from_rows(headers, rows[header_index + 1 :])
    if frame.empty:
        return []
    return [LoadedSheet(name="csv", frame=frame)]


def load_tables(path: str) -> list[LoadedSheet]:
    extension = Path(path).suffix.lower()
    if extension == ".csv":
        return _read_csv(path)
    if extension == ".xlsx":
        return _read_xlsx(path)
    raise ValueError(f"Tabular reading does not support {extension or 'this file type'}.")


def profile_frame(frame: pd.DataFrame) -> dict:
    columns = []
    for name in frame.columns:
        series = frame[name]
        missing = int(series.isna().sum() + sum(str(value).strip() == "" for value in series if not pd.isna(value) and not isinstance(value, (int, float))))
        columns.append(
            {
                "name": str(name),
                "non_null": int(series.notna().sum()),
                "missing": int(series.isna().sum()),
            }
        )
        _ = missing
    duplicated = int(frame.duplicated().sum())
    return {
        "rows": int(len(frame)),
        "columns": columns,
        "duplicate_rows": duplicated,
        "roles": detect_roles([str(column) for column in frame.columns]),
    }
