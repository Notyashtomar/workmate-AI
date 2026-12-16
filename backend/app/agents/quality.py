"""Grounding checks for narratives and tool results."""

from __future__ import annotations

import math
import re
from typing import Any

NUMBER_RE = re.compile(r"(?<![\w.])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?")


def extract_numbers(text: str) -> list[float]:
    numbers = []
    for match in NUMBER_RE.findall(text or ""):
        cleaned = match.replace("%", "").replace(",", "")
        try:
            number = float(cleaned)
        except ValueError:
            continue
        if math.isfinite(number):
            numbers.append(number)
    return numbers


def collect_numbers(value: Any) -> list[float]:
    if isinstance(value, bool) or value is None:
        return []
    if isinstance(value, (int, float)):
        return [float(value)] if math.isfinite(float(value)) else []
    if isinstance(value, str):
        return extract_numbers(value)
    if isinstance(value, dict):
        numbers = []
        for item in value.values():
            numbers.extend(collect_numbers(item))
        return numbers
    if isinstance(value, (list, tuple)):
        numbers = []
        for item in value:
            numbers.extend(collect_numbers(item))
        return numbers
    return []


def _variants(number: float) -> set[float]:
    return {round(number, places) for places in (0, 1, 2, 4)}


def numbers_are_grounded(text: str, facts: Any) -> tuple[bool, list[float]]:
    allowed: set[float] = set()
    for number in collect_numbers(facts):
        allowed |= _variants(number)
    unknown = []
    for number in extract_numbers(text):
        if not (_variants(number) & allowed):
            unknown.append(number)
    return not unknown, unknown


def template_narrative(objective: str, sections: list[dict]) -> str:
    lines = [f"Objective: {objective}", ""]
    for section in sections:
        lines.append(str(section.get("title") or "Result"))
        narrative = section.get("narrative")
        if narrative:
            lines.append(str(narrative))
        for item in section.get("metrics") or []:
            unit = f" {item['unit']}" if item.get("unit") else ""
            lines.append(f"- {item.get('label')}: {item.get('value')}{unit}")
        if section.get("error"):
            lines.append(f"This step did not complete: {section['error']}")
        lines.append("")
    lines.append("Figures in this summary are copied from the specialist calculations.")
    return "\n".join(lines).strip()


def validate_tool_result(result: dict | None) -> tuple[bool, str]:
    if not isinstance(result, dict):
        return False, "The specialist returned no structured result."
    if result.get("awaiting_approval"):
        return True, ""
    if result.get("ok") is not True:
        return False, str(result.get("error") or "The specialist reported that the step failed.")
    for key in ("title", "narrative", "metrics", "tables"):
        if key not in result:
            return False, f"The result is missing {key}."
    return True, ""
