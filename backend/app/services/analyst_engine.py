"""Independent review, profiling, and forecasting for the Data Analyst Agent."""

from __future__ import annotations

import pandas as pd

from app.services.finance_engine import category_rules, categorise
from app.services.result import blank_result, fail, metric, table
from app.services.statistics import forecast_linear, modified_zscores
from app.services.tabular import detect_roles, load_tables, profile_frame


def review_prior(prior: dict[str, dict], top_n: int = 5) -> dict:
    """Recompute specialist figures from their own tables. A mismatch fails the review."""
    findings = []
    mismatches = []
    for key, output in prior.items():
        signals = (output or {}).get("signals") or {}
        comparison = signals.get("comparison") or []
        if comparison and signals.get("top_entities") is not None:
            recomputed = []
            for row in comparison:
                previous = row.get("previous")
                current = row.get("current")
                stated = row.get("percent_change")
                if previous in (None, 0) or current is None:
                    expected = None
                else:
                    expected = round((float(current) - float(previous)) / float(previous) * 100, 2)
                if stated is not None and expected is not None and abs(float(stated) - expected) > 0.05:
                    mismatches.append(f"{key}: percent change for {row.get('entity')} does not match the period values.")
                if expected is not None:
                    recomputed.append((abs(expected), str(row.get("entity"))))
            recomputed.sort(reverse=True)
            expected_top = [entity for _, entity in recomputed[:top_n]]
            stated_top = [str(entity) for entity in signals.get("top_entities") or []]
            if stated_top and stated_top != expected_top:
                mismatches.append(f"{key}: ranked entities {stated_top} do not match a fresh ranking {expected_top}.")
            else:
                findings.append(f"{key}: deviation ranking matches the comparison table.")
        finance_rows = signals.get("rows") or []
        if finance_rows and signals.get("category_totals"):
            totals: dict[str, float] = {}
            for row in finance_rows:
                category = str(row.get("category"))
                totals[category] = round(totals.get(category, 0) + float(row.get("amount") or 0), 2)
            for category, amount in signals["category_totals"].items():
                if abs(float(amount) - totals.get(str(category), 0)) > 0.05:
                    mismatches.append(f"{key}: category total for {category} does not match the transaction rows.")
            amounts = [float(row["amount"]) for row in finance_rows if row.get("amount") is not None]
            outlier = modified_zscores(amounts)
            expected_unusual = {
                str(row.get("description"))
                for row, flagged in zip(finance_rows, outlier["flags"], strict=False)
                if flagged
            }
            stated_unusual = {str(item) for item in signals.get("unusual_descriptions") or []}
            if stated_unusual != expected_unusual:
                mismatches.append(f"{key}: unusual transactions do not match a fresh modified z-score pass.")
            else:
                findings.append(f"{key}: unusual-spend flags match a fresh modified z-score pass.")
        if "overdue_count" in signals:
            findings.append(f"{key}: overdue count {signals['overdue_count']} was recorded for the manager summary.")
    result = blank_result("Independent review")
    if not findings and not mismatches:
        result["narrative"] = "No numeric specialist output was available to recompute."
        result["warnings"].append("The review did not find a comparison table, expense ledger, or project count to check.")
        return result
    result["ok"] = not mismatches
    result["retryable"] = False
    result["methodology"] = [
        "Percent changes were recomputed as (current - previous) / previous.",
        "Category totals were recomputed by summing the transaction rows.",
        "Unusual spend was recomputed with the same modified z-score helper on the transaction amounts.",
    ]
    result["assumptions"] = ["The review checks the specialist tables. It does not invent a second dataset."]
    if mismatches:
        result["error"] = " ".join(mismatches)
        result["narrative"] = result["error"]
        result["warnings"] = mismatches
    else:
        result["narrative"] = "The specialist figures matched an independent recomputation. " + " ".join(findings)
    result["signals"] = {"findings": findings, "mismatches": mismatches}
    return result


def forecast_files(paths: list[str], periods: int = 3) -> dict:
    frames = []
    for path in paths:
        try:
            frames.extend(load_tables(path))
        except Exception:
            continue
    if not frames:
        return fail("Forecast", "No dataset was attached, so no forecast was produced.")
    sheet = max(frames, key=lambda item: len(item.frame))
    frame = sheet.frame
    roles = detect_roles([str(column) for column in frame.columns])
    measure = None
    for candidate in (roles.get("amount"), roles.get("volume"), roles.get("progress")):
        if candidate and candidate in frame.columns:
            measure = candidate
            break
    if measure is None:
        for column in frame.columns:
            numeric = pd.to_numeric(frame[column], errors="coerce")
            if numeric.notna().sum() >= 3:
                measure = str(column)
                frame = frame.copy()
                frame[measure] = numeric
                break
    if measure is None:
        return fail("Forecast", "No numeric series with at least 3 values was found.")
    if "period" in roles:
        grouped = frame.groupby(roles["period"], dropna=True)[measure]
        series = grouped.sum(min_count=1).sort_index()
        labels = [str(index) for index in series.index]
        values = [float(value) for value in series.tolist()]
    elif "date" in roles:
        work = frame.copy()
        work["_date"] = pd.to_datetime(work[roles["date"]], errors="coerce")
        work = work.dropna(subset=["_date"])
        work["_period"] = work["_date"].dt.to_period("M").astype(str)
        series = work.groupby("_period")[measure].sum(min_count=1).sort_index()
        labels = [str(index) for index in series.index]
        values = [float(value) for value in series.tolist()]
    else:
        values = [float(value) for value in pd.to_numeric(frame[measure], errors="coerce").dropna().tolist()]
        labels = [str(index + 1) for index in range(len(values))]
    forecast = forecast_linear(values, periods)
    if not forecast.get("ok"):
        return fail("Forecast", forecast.get("error", "Forecast failed."))
    result = blank_result("Forecast")
    result["narrative"] = (
        f"Fitted a linear trend to {forecast['observations']} observations of {measure}. "
        f"R-squared is {forecast['r_squared']}. The next {periods} periods are estimates, not actuals."
    )
    result["metrics"] = [
        metric("Observations", forecast["observations"]),
        metric("R-squared", forecast["r_squared"]),
        metric("Slope per period", forecast["slope_per_period"]),
    ]
    result["tables"] = [
        table("History", [{"period": label, "value": round(value, 2)} for label, value in zip(labels, values, strict=False)]),
        table("Forecast", forecast["forecasts"]),
    ]
    result["methodology"] = [forecast["method"]]
    result["assumptions"] = forecast["assumptions"]
    if forecast.get("cross_check_disagreement"):
        result["warnings"].append("scikit-learn and SciPy coefficients disagreed beyond the tolerance. The scikit-learn fit was reported.")
    result["signals"] = {"forecasts": forecast["forecasts"], "r_squared": forecast["r_squared"]}
    return result


def profile_files(paths: list[str]) -> dict:
    profiles = []
    for path in paths:
        try:
            sheets = load_tables(path)
        except Exception as exc:
            profiles.append({"file": path, "error": str(exc)})
            continue
        for sheet in sheets:
            profiles.append({"file": path, "sheet": sheet.name, "profile": profile_frame(sheet.frame), "warnings": sheet.warnings})
    result = blank_result("Dataset profile")
    if not profiles:
        return fail("Dataset profile", "No table could be profiled.")
    result["narrative"] = f"Profiled {len(profiles)} table(s). Duplicate and missing-value counts are in the profile."
    result["signals"] = {"profiles": profiles}
    result["methodology"] = ["Missing values are empty cells. Duplicate rows use the full row after header detection."]
    return result


def categorise_preview(text: str, memory: dict[str, str] | None = None) -> str:
    return categorise(text, category_rules(memory or {}))
