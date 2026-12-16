"""Email classification and drafting.

Drafts are not sent here. Sending is a separate approved side effect.
"""

from __future__ import annotations

import csv
from email import policy
from email.parser import BytesParser
from pathlib import Path

from app.services.result import blank_result, fail, metric, table

HIGH_FINANCE = ("invoice", "payment", "overdue", "remittance")
HIGH_ACTION = ("action required", "please review", "please send", "need the", "before friday", "urgent", "asap")
MEETING = ("meeting", "calendar", "invite", "thursday", "schedule")
LOW = ("unsubscribe", "newsletter", "digest")


def categorise_message(subject: str, body: str) -> tuple[str, str]:
    text = f"{subject} {body}".lower()
    if any(token in text for token in HIGH_FINANCE):
        return "finance", "high"
    if any(token in text for token in HIGH_ACTION):
        return "action", "high"
    if any(token in text for token in MEETING):
        return "meeting", "medium"
    if any(token in text for token in LOW):
        return "low_priority", "low"
    return "general", "normal"


def parse_eml(path: str) -> dict:
    message = BytesParser(policy=policy.default).parsebytes(Path(path).read_bytes())
    body = message.get_body(preferencelist=("plain", "html"))
    content = ""
    if body is not None:
        content = body.get_content()
    return {
        "message_id": message.get("message-id") or Path(path).name,
        "from": str(message.get("from") or ""),
        "to": str(message.get("to") or ""),
        "subject": str(message.get("subject") or ""),
        "date": str(message.get("date") or ""),
        "body": str(content or "")[:4000],
        "source_file": Path(path).name,
    }


def parse_email_csv(path: str) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        messages = []
        for index, row in enumerate(reader, start=1):
            normalised = {str(key or "").strip().lower(): value for key, value in row.items()}
            messages.append(
                {
                    "message_id": normalised.get("message_id") or f"row-{index}",
                    "from": normalised.get("from") or normalised.get("sender") or "",
                    "to": normalised.get("to") or "",
                    "subject": normalised.get("subject") or "",
                    "date": normalised.get("date") or "",
                    "body": normalised.get("body") or normalised.get("snippet") or "",
                    "source_file": Path(path).name,
                }
            )
    return messages


def load_messages_from_files(files: list[dict]) -> list[dict]:
    messages = []
    for item in files:
        extension = Path(item["path"]).suffix.lower()
        if extension == ".eml":
            messages.append(parse_eml(item["path"]))
        elif extension == ".csv":
            messages.extend(parse_email_csv(item["path"]))
    return messages


def draft_reply(message: dict) -> dict:
    category, priority = categorise_message(message.get("subject", ""), message.get("body", ""))
    subject = message.get("subject") or "(no subject)"
    if category == "low_priority":
        body = "No reply was drafted because the message looks like a newsletter or mailing-list notice."
        needs_reply = False
    else:
        needs_reply = priority in {"high", "medium"}
        body = (
            f"Hello,\n\n"
            f"Thank you for your message about \"{subject}\".\n\n"
            f"I have noted the request. I will confirm the facts and any date before this is sent.\n\n"
            f"Regards"
        )
    return {
        "message_id": message.get("message_id"),
        "from": message.get("from"),
        "subject": subject,
        "category": category,
        "priority": priority,
        "needs_reply": needs_reply,
        "summary": (message.get("body") or "")[:240],
        "draft_subject": f"Re: {subject}",
        "draft_body": body,
        "source": message.get("source") or message.get("source_file") or "mailbox",
    }


def review_messages(messages: list[dict], *, origin: str) -> dict:
    if not messages:
        return fail(
            "Email review",
            "No emails were available. Connect a mailbox or attach .eml or CSV exports. No inbox was invented.",
        )
    drafts = [draft_reply(message) for message in messages]
    actionable = [draft for draft in drafts if draft["needs_reply"]]
    result = blank_result("Email review")
    result["narrative"] = (
        f"Read {len(drafts)} messages from {origin}. {len(actionable)} look as though they need a reply. "
        "The drafts below have not been sent."
    )
    result["metrics"] = [
        metric("Messages", len(drafts)),
        metric("Need a reply", len(actionable)),
        metric("High priority", sum(1 for draft in drafts if draft["priority"] == "high")),
    ]
    result["tables"] = [
        table(
            "Messages",
            [
                {
                    "from": draft["from"],
                    "subject": draft["subject"],
                    "category": draft["category"],
                    "priority": draft["priority"],
                    "needs_reply": draft["needs_reply"],
                }
                for draft in drafts
            ],
        ),
        table(
            "Draft replies",
            [
                {"to": draft["from"], "subject": draft["draft_subject"], "body": draft["draft_body"]}
                for draft in actionable
            ],
        ),
    ]
    result["methodology"] = [
        "Categories are keyword rules over the subject and body.",
        "A draft is a proposal. Sending requires a separate approval and a connected mailbox.",
    ]
    result["assumptions"] = [f"Source of these messages: {origin}."]
    result["signals"] = {"drafts": drafts, "origin": origin}
    return result


def compose_management_email(prior: list[dict], memory: dict[str, str], objective: str) -> dict:
    recipient = memory.get("organisation.reporting_manager_email", "").strip() or "[reporting manager — no address stored]"
    lines = [f"Please find the summary for: {objective}", ""]
    for item in prior:
        if item.get("title"):
            lines.append(item["title"])
        for entry in (item.get("metrics") or [])[:6]:
            unit = entry.get("unit") or ""
            lines.append(f"- {entry.get('label')}: {entry.get('value')}{unit}")
        lines.append("")
    lines.append("The figures above were copied from the completed calculations.")
    draft = {
        "to": recipient,
        "subject": "Management summary",
        "body": "\n".join(lines).strip(),
        "needs_reply": False,
    }
    result = blank_result("Draft management email")
    result["narrative"] = f"A draft was prepared for {recipient}. It has not been sent."
    result["tables"] = [table("Draft", [draft])]
    result["signals"] = {"drafts": [draft], "origin": "task results"}
    result["assumptions"] = [
        "The recipient comes from organisation memory key organisation.reporting_manager_email when it is set.",
        "No email address was guessed." if recipient.startswith("[") else "The recipient address was read from organisation memory.",
    ]
    return result


def single_recipient(address: str) -> str:
    cleaned = (address or "").strip()
    if not cleaned or cleaned.startswith("["):
        raise ValueError("A single real recipient address is required before an email can be sent.")
    if any(separator in cleaned for separator in [",", ";", "\n"]):
        raise ValueError("Bulk and multi-recipient sending is disabled. Enter one recipient.")
    if cleaned.count("@") != 1:
        raise ValueError("The recipient is not a single email address.")
    return cleaned
