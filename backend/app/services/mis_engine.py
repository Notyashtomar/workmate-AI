"""Configurable operational KPI calculations for the MIS Agent."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from app.services.result import bar_chart, blank_result, fail, metric, table
from app.services.tabular import detect_roles, load_tables

DEFAULT_KPIS = [
    {
        "id": "on_time_rate",
        "label": "On-time rate",
        "agg": "ratio",
        "numerator": "on_time_departures",
        "denominator": "flights_handled",
        "format": "percent",
    },
    {
        "id": "delay_rate",
        "label": "Delay rate",
        "agg": "ratio",
        "numerator": "delayed_departures",
        "denominator": "flights_handled",
        "format": "percent",
    },
    {
        "id": "baggage_per_100",
        "label": "Baggage mishandled per 100 flights",
        "agg": "per_100",
        "numerator": "baggage_mishandled",
        "denominator": "flights_handled",
        "format": "number",
    },
    {
        "id": "incidents_per_100",
        "label": "Incidents per 100 flights",
        "agg": "per_100",
        "numerator": "incidents",
        "denominator": "flights_handled",
        "format": "number",
    },
    {
        "id": "hours_per_flight",
        "label": "Staff hours per flight",
        "agg": "ratio",
        "numerator": "staff_hours",
        "denominator": "flights_handled",
        "format": "number",
    },
]


def kpi_definitions(memory: dict[str, str]) -> tuple[list[dict], str | None]:
    raw = memory.get("kpi.definitions")
    if not raw:
        return DEFAULT_KPIS, None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return DEFAULT_KPIS, "kpi.definitions is not valid JSON, so the built-in KPI definitions were used."
    if not isinstance(parsed, list) or not parsed:
        return DEFAULT_KPIS, "kpi.definitions did not contain a list, so the built-in KPI definitions were used."
    cleaned = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        if not item.get("id") or not item.get("numerator") or not item.get("denominator"):
            continue
        cleaned.append(
            {
                "id": str(item["id"]),
                "label": str(item.get("label") or item["id"]),
                "agg": str(item.get("agg") or "ratio"),
                "numerator": str(item["numerator"]),
                "denominator": str(item["denominator"]),
                "format": str(item.get("format") or "number"),
            }
        )
    if not cleaned:
        return DEFAULT_KPIS, "kpi.definitions had no usable entries, so the built-in KPI definitions were used."
    return cleaned, None


def _numeric_frame(frame: pd.DataFrame, entity: str) -> pd.DataFrame:
    work = frame.copy()
    for column in list(work.columns):
        if column == entity:
            continue
        converted = pd.to_numeric(work[column], errors="coerce")
        if converted.notna().sum() >= max(1, int(0.5 * max(len(work), 1))):
            work[column] = converted
    numeric = [column for column in work.columns if column != entity and pd.api.types.is_numeric_dtype(work[column])]
    if not numeric:
        return work.iloc[0:0]
    grouped = work.groupby(entity, dropna=True)[numeric].sum(min_count=1).reset_index()
    return grouped


def _compute_kpi(frame: pd.DataFrame, definition: dict) -> float | None:
    numerator_name = definition["numerator"]
    denominator_name = definition["denominator"]
    if numerator_name not in frame.columns or denominator_name not in frame.columns:
        return None
    numerator = pd.to_numeric(frame[numerator_name], errors="coerce").sum(min_count=1)
    denominator = pd.to_numeric(frame[denominator_name], errors="coerce").sum(min_count=1)
    if pd.isna(numerator) or pd.isna(denominator) or float(denominator) == 0:
        return None
    value = float(numerator) / float(denominator)
    if definition.get("agg") == "per_100" or definition.get("format") == "per_100":
        value *= 100
    elif definition.get("format") == "percent":
        value *= 100
    return round(value, 2)


def rank_changes(previous: pd.DataFrame, current: pd.DataFrame, entity: str, metric_name: str) -> list[dict]:
    previous_index = previous.set_index(entity)[metric_name] if metric_name in previous.columns else pd.Series(dtype=float)
    current_index = current.set_index(entity)[metric_name] if metric_name in current.columns else pd.Series(dtype=float)
    rows = []
    for name in sorted(set(previous_index.index).union(set(current_index.index))):
        before = previous_index.get(name)
        after = current_index.get(name)
        before_value = None if before is None or pd.isna(before) else float(before)
        after_value = None if after is None or pd.isna(after) else float(after)
        percent = None
        note = ""
        if before_value in (None, 0) or after_value is None:
            note = "Percent change was not calculated because a period value is missing or the previous value is zero."
        else:
            percent = round((after_value - before_value) / before_value * 100, 2)
        rows.append(
            {
                "entity": str(name),
                "previous": None if before_value is None else round(before_value, 2),
                "current": None if after_value is None else round(after_value, 2),
                "absolute_change": None if before_value is None or after_value is None else round(after_value - before_value, 2),
                "percent_change": percent,
                "note": note,
            }
        )
    return sorted(rows, key=lambda row: abs(row["percent_change"]) if row["percent_change"] is not None else -1, reverse=True)


def _collect_periods(files: list[tuple[str, pd.DataFrame]]) -> tuple[list[tuple[str, pd.DataFrame]], list[str]]:
    assumptions: list[str] = []
    collected: list[tuple[str, pd.DataFrame]] = []
    for filename, frame in files:
        roles = detect_roles([str(column) for column in frame.columns])
        if "period" in roles:
            for period, group in frame.groupby(roles["period"], dropna=True):
                collected.append((str(period), group.copy()))
        else:
            collected.append((Path(filename).stem, frame.copy()))
            assumptions.append(f"{filename} has no period column. The file name was used as the period label.")
    merged: dict[str, list[pd.DataFrame]] = {}
    order: list[str] = []
    for label, frame in collected:
        if label not in merged:
            order.append(label)
            merged[label] = []
        merged[label].append(frame)
    periods = [(label, pd.concat(merged[label], ignore_index=True)) for label in order]
    periods.sort(key=lambda item: item[0])
    return periods, assumptions


def analyse_operational(paths: list[str], memory: dict[str, str] | None = None, top_n: int = 5) -> dict:
    memory = memory or {}
    loaded: list[tuple[str, pd.DataFrame]] = []
    warnings: list[str] = []
    for path in paths:
        try:
            sheets = load_tables(path)
        except Exception as exc:
            warnings.append(f"Could not read {Path(path).name}: {exc}")
            continue
        for sheet in sheets:
            warnings.extend(sheet.warnings)
            loaded.append((Path(path).name, sheet.frame))
    if not loaded:
        return fail("Operational report", "No readable Excel or CSV tables were attached.")
    definitions, definition_warning = kpi_definitions(memory)
    if definition_warning:
        warnings.append(definition_warning)
    sample = max((frame for _, frame in loaded), key=len)
    roles = detect_roles([str(column) for column in sample.columns])
    if "entity" not in roles:
        return fail(
            "Operational report",
            "No station, department, or other entity column was found. Columns were: " + ", ".join(map(str, sample.columns)) + ".",
        )
    entity = roles["entity"]
    periods, assumptions = _collect_periods(loaded)
    if not periods:
        return fail("Operational report", "The files did not contain any data rows.")
    aggregated = [(label, _numeric_frame(frame, entity)) for label, frame in periods]
    aggregated = [(label, frame) for label, frame in aggregated if not frame.empty]
    if not aggregated:
        return fail("Operational report", "Numeric measures could not be aggregated by " + entity + ".")
    current_label, current = aggregated[-1]
    columns = list(current.columns)
    configured_metric = memory.get("mis.primary_metric", "")
    if configured_metric in columns:
        primary = configured_metric
        assumptions.append(f"Primary metric '{primary}' came from organisation memory.")
    elif roles.get("volume") in columns:
        primary = roles["volume"]
        assumptions.append(f"Primary metric '{primary}' was detected from the column name.")
    else:
        numeric_columns = [column for column in columns if column != entity]
        if not numeric_columns:
            return fail("Operational report", "No numeric measure was found to rank.")
        primary = numeric_columns[0]
        assumptions.append(f"Primary metric '{primary}' is the first numeric column. Set memory key mis.primary_metric to override it.")
    result = blank_result("Operational performance")
    result["warnings"] = warnings
    result["assumptions"] = assumptions
    kpi_rows = []
    for definition in definitions:
        value = _compute_kpi(current, definition)
        if value is None:
            result["assumptions"].append(
                f"KPI '{definition['label']}' was not calculated because {definition['numerator']} or {definition['denominator']} is missing or the denominator is zero."
            )
            continue
        kpi_rows.append({"kpi": definition["label"], "period": current_label, "value": value, "unit": "%" if definition.get("format") == "percent" else ""})
    result["tables"].append(table(f"KPIs for {current_label}", kpi_rows))
    for row in kpi_rows:
        result["metrics"].append(metric(row["kpi"], row["value"], row["unit"]))
    result["metrics"].append(metric("Entities", int(current[entity].nunique())))
    result["metrics"].append(metric("Primary metric total", round(float(current[primary].sum()), 2), primary))
    comparison_rows: list[dict] = []
    if len(aggregated) >= 2:
        previous_label, previous = aggregated[-2]
        comparison_rows = rank_changes(previous, current, entity, primary)
        for row in comparison_rows:
            row["previous_period"] = previous_label
            row["current_period"] = current_label
        result["tables"].append(table("Period comparison", comparison_rows, limit=100))
        ranked = [row for row in comparison_rows if row["percent_change"] is not None][:top_n]
        result["tables"].append(table(f"Largest {min(top_n, len(ranked))} deviations", ranked, limit=top_n))
        result["metrics"].append(metric("Periods compared", f"{previous_label} to {current_label}"))
        result["charts"].append(
            bar_chart(
                f"{primary} percent change",
                [{"label": row["entity"], "value": row["percent_change"], "series": "Percent change"} for row in ranked],
            )
        )
        result["narrative"] = (
            f"Compared {previous_label} with {current_label} using {primary}. "
            f"The largest deviations are {', '.join(row['entity'] + ' ' + format(row['percent_change'], '.2f') + '%' for row in ranked) or 'not available'}."
        )
        result["signals"] = {
            "primary_metric": primary,
            "previous_period": previous_label,
            "current_period": current_label,
            "top_entities": [row["entity"] for row in ranked],
            "comparison": comparison_rows,
            "kpi": kpi_rows,
        }
    else:
        result["assumptions"].append("Only one period was found, so deviations were not calculated.")
        result["narrative"] = f"Calculated a single-period view for {current_label}. A comparison was not possible."
        result["charts"].append(
            bar_chart(
                primary,
                [{"label": str(row[entity]), "value": row[primary], "series": primary} for _, row in current.head(12).iterrows()],
            )
        )
        result["signals"] = {"primary_metric": primary, "current_period": current_label, "top_entities": [], "comparison": [], "kpi": kpi_rows}
    result["methodology"] = [
        "Rows were summed by the detected entity column.",
        "KPIs use the configured numerator and denominator. Ratios with format percent are multiplied by 100.",
        "Deviations are the absolute percent change in the primary metric between the two latest periods.",
        "Entities whose previous value is zero or missing are listed but not ranked by percent.",
    ]
    return result
