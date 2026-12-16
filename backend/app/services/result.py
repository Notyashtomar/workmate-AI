"""Shared result shape returned by every specialist tool."""

from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd


def blank_result(title: str) -> dict[str, Any]:
    return {
        "ok": True,
        "retryable": False,
        "awaiting_approval": False,
        "title": title,
        "narrative": "",
        "metrics": [],
        "tables": [],
        "charts": [],
        "methodology": [],
        "assumptions": [],
        "warnings": [],
        "sources": [],
        "files_written": [],
        "signals": {},
        "error": None,
        "approval": None,
        "perform_side_effect": None,
        "side_effect_payload": None,
    }


def fail(title: str, error: str, *, retryable: bool = False) -> dict[str, Any]:
    result = blank_result(title)
    result["ok"] = False
    result["retryable"] = retryable
    result["error"] = error
    result["narrative"] = error
    return result


def metric(label: str, value: Any, unit: str = "", delta: Any | None = None) -> dict[str, Any]:
    return {"label": label, "value": jsonable(value), "unit": unit, "delta": jsonable(delta)}


def table(title: str, rows: list[dict], columns: list[str] | None = None, limit: int = 100) -> dict[str, Any]:
    materialised = [{key: jsonable(value) for key, value in row.items()} for row in rows]
    if columns is None and materialised:
        columns = list(materialised[0].keys())
    shown = materialised[:limit]
    return {
        "title": title,
        "columns": columns or [],
        "rows": shown,
        "row_count": len(materialised),
        "truncated": len(materialised) > limit,
    }


def bar_chart(title: str, points: list[dict[str, Any]]) -> dict[str, Any]:
    clean = []
    for point in points:
        value = point.get("value")
        if value is None:
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(number):
            continue
        clean.append({"label": str(point.get("label", "")), "value": number, "series": str(point.get("series", "Value"))})
    return {"title": title, "type": "bar", "points": clean[:24]}


def jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (datetime, date, pd.Timestamp)):
        return value.isoformat()
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    if pd.isna(value):
        return None
    return str(value)
