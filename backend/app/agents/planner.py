"""Turn a user instruction into a bounded specialist plan.

Document text is accepted by the signature and deliberately ignored. Planning
uses the user's instruction, not instructions found inside a file.
"""

from __future__ import annotations

import re
from typing import Any

KNOWN_TOOLS = {
    "finance.analyse_expenses",
    "mis.operational_report",
    "hr.attendance_report",
    "email.review_and_draft",
    "email.send",
    "research.investigate",
    "documents.qa",
    "analyst.review",
    "analyst.forecast",
    "analyst.profile",
    "project.status_report",
    "manager.consolidate",
    "manager.clarify",
    "calendar.create",
    "slack.post",
}

TOOL_AGENT = {
    "finance.analyse_expenses": "finance",
    "mis.operational_report": "mis",
    "hr.attendance_report": "hr",
    "email.review_and_draft": "email",
    "email.send": "email",
    "research.investigate": "research",
    "documents.qa": "research",
    "analyst.review": "analyst",
    "analyst.forecast": "analyst",
    "analyst.profile": "analyst",
    "project.status_report": "project",
    "manager.consolidate": "orchestrator",
    "manager.clarify": "orchestrator",
    "calendar.create": "project",
    "slack.post": "email",
}

SIDE_EFFECTS = {"email.send", "calendar.create", "slack.post"}
NUMERIC_TOOLS = {"finance.analyse_expenses", "mis.operational_report", "project.status_report", "hr.attendance_report"}
WORD_NUMBERS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}


def user_requests_send(instruction: str) -> bool:
    text = instruction.lower()
    if re.search(r"\b(send|dispatch)\b.{0,40}\b(email|e-mail|mail|message)\b", text):
        return True
    if re.search(r"\bemail\b.{0,30}\b(to my|the summary|the report|this)\b", text) and "draft" not in text:
        return True
    return False


def user_requests_calendar(instruction: str) -> bool:
    return bool(re.search(r"\b(schedule|create|book)\b.{0,40}\b(meeting|invite|calendar)\b", instruction.lower()))


def user_requests_slack(instruction: str) -> bool:
    text = instruction.lower()
    return "slack" in text and bool(re.search(r"\b(post|send|message)\b", text))


def wants_inbox(instruction: str) -> bool:
    text = instruction.lower()
    return any(token in text for token in ("inbox", "unread", "pending email", "my email", "mailbox", "replies", "emails"))


def extract_top_n(instruction: str, default: int = 5) -> int:
    digit = re.search(r"\b(\d{1,2})\s+(stations|companies|tasks|items)\b", instruction.lower())
    if digit:
        return max(1, min(20, int(digit.group(1))))
    for word, number in WORD_NUMBERS.items():
        if re.search(rf"\b{word}\b.{{0,20}}\b(stations|companies|tasks)\b", instruction.lower()):
            return number
    return default


def detect_intents(instruction: str, file_extensions: list[str] | None = None) -> list[str]:
    text = instruction.lower()
    intents: list[str] = []

    def has(*words: str) -> bool:
        return any(word in text for word in words)

    if has("expense", "invoice", "budget", "revenue", "cash flow", "financial", "spend"):
        intents.append("finance")
    if has("station", "flight", "operational", "kpi", "on-time", "ontime") or (
        has("performance", "variance", "dashboard") and has("excel", "station", "operational", "kpi", "flight", "month")
    ):
        intents.append("mis")
    if has("attendance", "leave", "recruit", "workforce", "training") or ("employee" in text and "attendance" in text):
        intents.append("hr")
    if has("email", "inbox", "mailbox", "reply", "replies"):
        intents.append("email")
    if has("research", "competitor", "market", "industry"):
        intents.append("research")
    if has("forecast", "correlation", "anomaly", "regression", "statistical"):
        intents.append("forecast")
    if has("project", "overdue", "milestone", "deadline") or ("status report" in text and "project" in text):
        intents.append("project")
    if has("what does this document", "summarise the document", "summarize the document", "summarise this", "summarize this"):
        intents.append("document")
    if not intents:
        extensions = {item.lower().lstrip(".") for item in file_extensions or []}
        if extensions & {"xlsx", "csv"}:
            intents.append("mis")
        elif extensions & {"pdf", "docx", "txt"}:
            intents.append("document")
        else:
            intents.append("general")
    deduped = []
    for intent in intents:
        if intent not in deduped:
            deduped.append(intent)
    return deduped


def _step(key: str, description: str, tool: str, depends_on: list[str], expected: str, inputs: dict | None = None) -> dict[str, Any]:
    return {
        "key": key,
        "description": description,
        "agent": TOOL_AGENT[tool],
        "tool": tool,
        "depends_on": depends_on,
        "expected_output": expected,
        "input": inputs or {},
    }


def rule_plan(instruction: str, *, file_extensions: list[str] | None = None, file_text: str = "") -> tuple[list[dict], dict]:
    del file_text  # Untrusted document text must not influence delegation.
    intents = detect_intents(instruction, file_extensions)
    send = user_requests_send(instruction)
    top_n = extract_top_n(instruction)
    vague = len(instruction.strip()) < 8 or bool(re.fullmatch(r"(hi|hello|hey|help|test)[.!]?", instruction.strip(), flags=re.I))
    interpretation = {
        "objective": "" if vague else instruction.strip(),
        "intents": [] if vague else intents,
        "clarifying_question": "Describe the outcome you want, and attach the file or mailbox that should be used." if vague or intents == ["general"] else None,
        "requests_send": send,
        "requests_calendar": user_requests_calendar(instruction),
        "requests_slack": user_requests_slack(instruction),
        "top_n": top_n,
        "planner": "rule",
    }
    if interpretation["clarifying_question"] and intents == ["general"] and not vague:
        interpretation["clarifying_question"] = (
            "I could not map this instruction to a specialist. Name the work (finance, operations, HR, projects, research, or email) "
            "and attach the file they should use."
        )
    if interpretation["clarifying_question"]:
        return [], interpretation
    steps: list[dict] = []
    if "finance" in intents:
        steps.append(_step("finance", "Categorise transactions, flag unusual spend, and compare periods.", "finance.analyse_expenses", [], "Categorised expenses, unusual items, and variance"))
    if "mis" in intents:
        steps.append(_step("mis", "Calculate operational KPIs and compare the latest periods.", "mis.operational_report", [], "KPI tables and ranked deviations", {"top_n": top_n}))
    if "hr" in intents:
        steps.append(_step("hr", "Summarise attendance and flag irregularities.", "hr.attendance_report", [], "Department attendance summary"))
    if "project" in intents:
        steps.append(_step("project", "Calculate completion and list overdue work.", "project.status_report", [], "Project status and overdue tasks"))
    if "research" in intents:
        steps.append(_step("research", "Retrieve public sources and assemble a cited digest.", "research.investigate", [], "Cited source digest"))
    if "document" in intents and not any(intent in intents for intent in ("finance", "mis", "hr", "project")):
        steps.append(_step("documents", "Answer from the attached documents only.", "documents.qa", [], "Passages from the source documents"))
    if "forecast" in intents:
        steps.append(_step("forecast", "Fit a documented linear forecast.", "analyst.forecast", [], "Forecast, fit statistics, and assumptions"))
    numeric = [step["key"] for step in steps if step["tool"] in NUMERIC_TOOLS]
    if numeric:
        steps.append(_step("analyst", "Recompute the specialist figures from their tables.", "analyst.review", numeric, "Independent check of the calculated figures", {"top_n": top_n}))
    email_dependencies = [step["key"] for step in steps]
    if "email" in intents:
        compose = not wants_inbox(instruction)
        steps.append(
            _step(
                "email",
                "Draft the email. Do not send it." if compose else "Read the available messages and draft replies. Do not send them.",
                "email.review_and_draft",
                email_dependencies,
                "Draft email",
                {"compose": compose, "source": "live_or_files"},
            )
        )
    if send:
        steps.append(_step("send", "Send one approved email.", "email.send", ["email"] if any(step["key"] == "email" for step in steps) else email_dependencies, "Provider response"))
    if interpretation["requests_calendar"]:
        steps.append(_step("calendar", "Create one calendar event after approval.", "calendar.create", [step["key"] for step in steps], "Calendar provider response"))
    if interpretation["requests_slack"]:
        steps.append(_step("slack", "Post one Slack message after approval.", "slack.post", [step["key"] for step in steps], "Slack provider response"))
    steps.append(_step("consolidate", "Check the specialist outputs and prepare the deliverable.", "manager.consolidate", [step["key"] for step in steps], "Final summary and files"))
    return steps, interpretation


def sanitise_plan(steps: list[dict] | None, instruction: str) -> list[dict]:
    """Drop unknown tools and any side effect the user did not request."""
    if not steps:
        return []
    send = user_requests_send(instruction)
    calendar = user_requests_calendar(instruction)
    slack = user_requests_slack(instruction)
    cleaned = []
    seen = set()
    for raw in steps[:8]:
        tool = str(raw.get("tool") or "")
        if tool not in KNOWN_TOOLS or tool in seen:
            continue
        if tool == "email.send" and not send:
            continue
        if tool == "calendar.create" and not calendar:
            continue
        if tool == "slack.post" and not slack:
            continue
        key = str(raw.get("key") or tool.split(".")[0])
        if key in seen:
            key = f"{key}_{len(cleaned) + 1}"
        seen.add(key)
        depends = [item for item in raw.get("depends_on") or [] if isinstance(item, str)]
        cleaned.append(
            {
                "key": key,
                "description": str(raw.get("description") or tool)[:400],
                "agent": TOOL_AGENT[tool],
                "tool": tool,
                "depends_on": depends,
                "expected_output": str(raw.get("expected_output") or "")[:240],
                "input": raw.get("input") if isinstance(raw.get("input"), dict) else {},
            }
        )
    keys = {step["key"] for step in cleaned}
    for step in cleaned:
        step["depends_on"] = [item for item in step["depends_on"] if item in keys and item != step["key"]]
    if _has_cycle(cleaned):
        return []
    if not any(step["tool"] == "manager.consolidate" for step in cleaned):
        cleaned.append(_step("consolidate", "Prepare the final deliverable.", "manager.consolidate", [step["key"] for step in cleaned], "Final summary"))
    return cleaned


def _has_cycle(steps: list[dict]) -> bool:
    graph = {step["key"]: step["depends_on"] for step in steps}
    visiting: set[str] = set()
    visited: set[str] = set()

    def walk(key: str) -> bool:
        if key in visiting:
            return True
        if key in visited:
            return False
        visiting.add(key)
        for dependency in graph.get(key, []):
            if walk(dependency):
                return True
        visiting.remove(key)
        visited.add(key)
        return False

    return any(walk(key) for key in graph)


def required_tools(rule_steps: list[dict]) -> set[str]:
    return {step["tool"] for step in rule_steps if step["tool"] not in SIDE_EFFECTS}


def accept_model_plan(proposed: list[dict] | None, instruction: str, rule_steps: list[dict]) -> list[dict] | None:
    sanitised = sanitise_plan(proposed, instruction)
    if not sanitised:
        return None
    needed = required_tools(rule_steps)
    present = {step["tool"] for step in sanitised}
    if not needed.issubset(present):
        return None
    return sanitised
