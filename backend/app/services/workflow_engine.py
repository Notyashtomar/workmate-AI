"""Pure workflow scheduler.

The executor supplies side effects. This module only decides which nodes are
ready, which are skipped by a condition, and whether a retry should be attempted.
"""

from __future__ import annotations

from typing import Any


def dig(payload: dict, path: str) -> Any:
    current: Any = payload
    for part in [piece for piece in path.split(".") if piece]:
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit():
            index = int(part)
            if index >= len(current):
                return None
            current = current[index]
        else:
            return None
    return current


def evaluate_condition(config: dict, results: dict) -> tuple[bool, str]:
    source = results.get(config.get("source", ""), {})
    actual = dig(source if isinstance(source, dict) else {}, str(config.get("path", "")))
    expected = config.get("value")
    op = config.get("op", "==")
    operations = {
        ">": lambda left, right: left > right,
        ">=": lambda left, right: left >= right,
        "<": lambda left, right: left < right,
        "<=": lambda left, right: left <= right,
        "==": lambda left, right: left == right,
        "!=": lambda left, right: left != right,
    }
    if op not in operations:
        return False, f"Operator {op} is not supported."
    try:
        return bool(operations[op](actual, expected)), ""
    except TypeError:
        return False, "The condition values could not be compared."


def dependency_state(node_id: str, edges: list[dict], results: dict, skipped: set[str]) -> str:
    incoming = [edge for edge in edges if edge.get("target") == node_id]
    if not incoming:
        return "ready"
    waiting = False
    active = False
    for edge in incoming:
        source = edge.get("source")
        if source in skipped:
            continue
        if source not in results:
            waiting = True
            continue
        result = results[source]
        passed = bool(result.get("passed", result.get("ok", False)))
        when = edge.get("when", "always")
        if when == "always" or (when == "true" and passed) or (when == "false" and not passed):
            active = True
    if waiting:
        return "waiting"
    return "ready" if active else "skip"


def next_wave(nodes: list[dict], edges: list[dict], results: dict, skipped: set[str] | None = None) -> dict:
    skipped = skipped or set()
    remaining = [node for node in nodes if node.get("id") not in results and node.get("id") not in skipped]
    if not remaining:
        return {"ready": [], "skip": [], "done": True, "blocked": False}
    ready = []
    skip = []
    for node in remaining:
        if node.get("type") == "trigger" and node.get("id") not in results:
            ready.append(node)
            continue
        state = dependency_state(str(node.get("id")), edges, results, skipped)
        if state == "ready":
            ready.append(node)
        elif state == "skip":
            skip.append(node)
    if not ready and not skip:
        return {"ready": [], "skip": [], "done": False, "blocked": True}
    return {"ready": ready, "skip": skip, "done": False, "blocked": False}


def retry_decision(result: dict, attempts: int, max_retries: int) -> str:
    if result.get("ok"):
        return "done"
    if result.get("paused") or result.get("awaiting_approval"):
        return "pause"
    if result.get("retryable") and attempts < max_retries:
        return "retry"
    return "fail"
