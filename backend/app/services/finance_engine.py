"""Deterministic expense analysis for the Finance Agent."""

from __future__ import annotations

import json
from collections import defaultdict

import pandas as pd

from app.services.result import bar_chart, blank_result, fail, metric, table
from app.services.statistics import modified_zscores
from app.services.tabular import detect_roles, load_tables

DEFAULT_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("Fuel", ("fuel", "atf", "petroleum")),
    ("Ground handling", ("ground handling", "ramp service")),
    ("Catering", ("catering", "canteen", "meal")),
    ("Payroll", ("salary", "payroll", "wages")),
    ("Travel", ("hotel", "airfare", "offsite", "travel", "uber", "ola")),
    ("Software", ("software", "saas", "subscription", "license")),
    ("Utilities", ("electricity", "utility", "internet", "broadband")),
    ("Maintenance", ("maintenance", "repair", "spares")),
    ("Professional services", ("consulting", "legal", "audit", "professional")),
    ("Office", ("stationery", "office supplies", "printing")),
]


def category_rules(memory: dict[str, str]) -> list[tuple[str, tuple[str, ...]]]:
    raw = memory.get("finance.category_rules")
    if not raw:
        return DEFAULT_RULES
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return DEFAULT_RULES
    rules = []
    for item in parsed:
        category = str(item.get("category", "")).strip()
        keywords = tuple(str(word).strip().lower() for word in item.get("keywords", []) if str(word).strip())
        if category and keywords:
            rules.append((category, keywords))
    return rules or DEFAULT_RULES


def categorise(text: str, rules: list[tuple[str, tuple[str, ...]]]) -> str:
    lowered = text.lower()
    for category, keywords in rules:
        if any(keyword in lowered for keyword in keywords):
            return category
    return "Uncategorised"


def _rules_from_context(memory: dict[str, str]) -> list[tuple[str, tuple[str, ...]]]:
    return category_rules(memory)


def analyse_frames(frames: list[pd.DataFrame], memory: dict[str, str] | None = None) -> dict:
    memory = memory or {}
    if not frames:
        return fail("Expense analysis", "No tabular expense data was provided.")
    chosen = max(frames, key=lambda frame: len(frame))
    roles = detect_roles([str(column) for column in chosen.columns])
    if "amount" not in roles:
        return fail(
            "Expense analysis",
            "No amount column was found. Columns were: " + ", ".join(map(str, chosen.columns)) + ".",
        )
    rules = _rules_from_context(memory)
    work = chosen.copy()
    work["_amount"] = pd.to_numeric(work[roles["amount"]], errors="coerce")
    invalid_amounts = int(work["_amount"].isna().sum())
    text_columns = [roles[role] for role in ("vendor", "description", "category") if role in roles]
    if not text_columns:
        text_columns = [column for column in work.columns if column != roles["amount"]][:2]
    rows = []
    for index, record in work.iterrows():
        blob = " ".join(str(record[column]) for column in text_columns if str(record[column]) not in {"nan", "None"})
        amount = record["_amount"]
        rows.append(
            {
                "row": int(index) + 1,
                "date": None if "date" not in roles else record[roles["date"]],
                "period": None if "period" not in roles else str(record[roles["period"]]),
                "vendor": None if "vendor" not in roles else record[roles["vendor"]],
                "description": blob,
                "category": categorise(blob, rules),
                "amount": None if pd.isna(amount) else round(float(amount), 2),
            }
        )
    numeric_rows = [row for row in rows if row["amount"] is not None]
    outlier = modified_zscores([row["amount"] for row in numeric_rows])
    flags = outlier["flags"]
    scores = outlier["scores"]
    for position, row in enumerate(numeric_rows):
        row["unusual"] = bool(flags[position]) if position < len(flags) else False
        row["modified_z"] = scores[position] if position < len(scores) else None
    for row in numeric_rows:
        row["unusual_reason"] = "Modified z-score above 3.5." if row["unusual"] else ""
    totals: dict[str, float] = defaultdict(float)
    for row in numeric_rows:
        totals[row["category"]] += row["amount"]
    category_rows = [
        {"category": category, "amount": round(amount, 2), "transactions": sum(1 for row in numeric_rows if row["category"] == category)}
        for category, amount in sorted(totals.items(), key=lambda item: item[1], reverse=True)
    ]
    period_rows = []
    periods = [row["period"] for row in numeric_rows if row["period"] not in {None, "None", "nan"}]
    unique_periods = sorted(set(periods))
    variance_rows = []
    if len(unique_periods) >= 2:
        previous, current = unique_periods[-2], unique_periods[-1]
        for category in sorted(totals):
            before = sum(row["amount"] for row in numeric_rows if row["category"] == category and row["period"] == previous)
            after = sum(row["amount"] for row in numeric_rows if row["category"] == category and row["period"] == current)
            delta = after - before
            percent = None if before == 0 else round(delta / before * 100, 2)
            variance_rows.append(
                {
                    "category": category,
                    "previous_period": previous,
                    "previous_amount": round(before, 2),
                    "current_period": current,
                    "current_amount": round(after, 2),
                    "delta": round(delta, 2),
                    "percent_change": percent,
                }
            )
        period_rows = variance_rows
        median_amount = float(pd.Series([row["amount"] for row in numeric_rows]).median())
        new_categories = {
            row["category"]
            for row in variance_rows
            if row["previous_amount"] == 0 and row["current_amount"] > median_amount
        }
        for row in numeric_rows:
            if row["period"] == current and row["category"] in new_categories:
                row["unusual"] = True
                reason = "New category in the latest period, above the median transaction."
                row["unusual_reason"] = reason if not row["unusual_reason"] else f"{row['unusual_reason']} {reason}"
    unusual = [row for row in numeric_rows if row["unusual"]]
    total = round(sum(row["amount"] for row in numeric_rows), 2)
    result = blank_result("Expense analysis")
    z_count = sum(1 for row in numeric_rows if "Modified z-score" in row.get("unusual_reason", ""))
    new_count = sum(1 for row in unusual if "New category" in row.get("unusual_reason", ""))
    result["narrative"] = (
        f"Categorised {len(numeric_rows)} transactions totalling {total:.2f}. "
        f"{z_count} failed the modified z-score test. "
        f"{new_count} are in a category that did not appear in the previous period and are above the median transaction."
    )
    result["metrics"] = [
        metric("Transactions", len(numeric_rows)),
        metric("Total amount", total),
        metric("Unusual transactions", len(unusual)),
        metric("Categories", len(category_rows)),
    ]
    result["tables"] = [
        table("Spend by category", category_rows),
        table("Unusual transactions", unusual, limit=50),
    ]
    if period_rows:
        result["tables"].append(table("Period variance", period_rows))
        result["metrics"].append(metric("Periods compared", f"{unique_periods[-2]} to {unique_periods[-1]}"))
    else:
        result["assumptions"].append("Fewer than two periods were present, so a period comparison was not calculated.")
    result["charts"] = [bar_chart("Spend by category", [{"label": row["category"], "value": row["amount"], "series": "Amount"} for row in category_rows])]
    result["methodology"] = [
        "Categories come from keyword rules in organisation memory key finance.category_rules, or the built-in rule list.",
        outlier["method"] + ".",
        outlier["note"],
        "Totals are sums of the numeric amount column. Invalid amounts were excluded.",
        "A current-period transaction is also flagged when its category total was zero in the previous period and the transaction is above the median amount.",
    ]
    result["assumptions"] = result["assumptions"] + [
        "A transaction can match only the first keyword rule.",
        "The amount column is taken as the expense value. Credit notes are not inferred unless they are negative numbers in that column.",
    ]
    if invalid_amounts:
        result["warnings"].append(f"{invalid_amounts} rows had a non-numeric amount and were excluded.")
    result["signals"] = {
        "total": total,
        "unusual_descriptions": [row["description"] for row in numeric_rows if row["modified_z"] is not None and row["unusual"] and "Modified z-score" in row["unusual_reason"]],
        "category_totals": {row["category"]: row["amount"] for row in category_rows},
        "rows": numeric_rows[:2000],
    }
    return result


def analyse_files(paths: list[str], memory: dict[str, str] | None = None) -> dict:
    frames = []
    warnings = []
    for path in paths:
        try:
            sheets = load_tables(path)
        except Exception as exc:
            warnings.append(f"{path}: {exc}")
            continue
        frames.extend(sheet.frame for sheet in sheets)
        warnings.extend(warning for sheet in sheets for warning in sheet.warnings)
    result = analyse_frames(frames, memory)
    result["warnings"] = warnings + result.get("warnings", [])
    return result
