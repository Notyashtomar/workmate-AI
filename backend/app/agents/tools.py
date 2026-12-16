"""Tool boundary for specialist employees.

Tools return structured results. External sends are described here and executed
by the runner only after an approval record is approved.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from app.agents.quality import numbers_are_grounded, template_narrative
from app.agents.llm import narrate_with_model
from app.services import analyst_engine, document_engine, email_engine, finance_engine, hr_engine, mis_engine, project_engine, research_engine
from app.services.report_writer import write_excel, write_pdf
from app.services.result import blank_result, fail

logger = logging.getLogger(__name__)


@dataclass
class ToolContext:
    organisation_id: str
    organisation_name: str
    instruction: str
    storage_dir: str
    subtask_id: str
    files: list[dict] = field(default_factory=list)
    memory: dict[str, str] = field(default_factory=dict)
    permissions: set[str] = field(default_factory=set)
    prior: dict[str, dict] = field(default_factory=dict)
    approval_status: str | None = None
    edited_payload: dict | None = None
    emails: list[dict] | None = None
    email_error: str | None = None
    input: dict = field(default_factory=dict)
    top_n: int = 5
    system_instructions: str = ""


def _paths(ctx: ToolContext, extensions: set[str] | None = None) -> list[str]:
    paths = []
    for item in ctx.files:
        extension = str(item.get("extension") or Path(item["path"]).suffix.lstrip(".")).lower()
        if extensions and extension not in extensions:
            continue
        paths.append(item["path"])
    return paths


def _artifact(ctx: ToolContext, filename: str) -> tuple[Path, str]:
    safe = "".join(character if character.isalnum() or character in ".-" else "-" for character in filename)
    relative = f"{ctx.organisation_id}/generated/{ctx.subtask_id}/{safe}"
    path = Path(ctx.storage_dir) / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    return path, relative.replace("\\", "/")


def _attach_reports(ctx: ToolContext, result: dict, stem: str) -> dict:
    if not result.get("ok"):
        return result
    sections = [result]
    excel_path, excel_rel = _artifact(ctx, f"{stem}.xlsx")
    pdf_path, pdf_rel = _artifact(ctx, f"{stem}.pdf")
    write_excel(excel_path, result.get("title") or stem, sections)
    write_pdf(pdf_path, result.get("title") or stem, sections, ctx.organisation_name)
    result["files_written"] = [
        {"stored_name": excel_rel, "filename": excel_path.name, "kind": "xlsx", "size": excel_path.stat().st_size},
        {"stored_name": pdf_rel, "filename": pdf_path.name, "kind": "pdf", "size": pdf_path.stat().st_size},
    ]
    return result


def finance_analyse(ctx: ToolContext) -> dict:
    paths = _paths(ctx, {"xlsx", "csv"})
    result = finance_engine.analyse_files(paths, ctx.memory)
    return _attach_reports(ctx, result, "expense-report")


def mis_report(ctx: ToolContext) -> dict:
    paths = _paths(ctx, {"xlsx", "csv"})
    top_n = int(ctx.input.get("top_n") or ctx.top_n or 5)
    result = mis_engine.analyse_operational(paths, ctx.memory, top_n=top_n)
    return _attach_reports(ctx, result, "operational-report")


def hr_report(ctx: ToolContext) -> dict:
    paths = _paths(ctx, {"xlsx", "csv"})
    result = hr_engine.analyse_attendance(paths, allow_pii="hr.pii.read" in ctx.permissions)
    return _attach_reports(ctx, result, "attendance-report")


def project_report(ctx: ToolContext) -> dict:
    paths = _paths(ctx, {"xlsx", "csv"})
    result = project_engine.analyse_projects(paths)
    return _attach_reports(ctx, result, "project-status")


def analyst_review(ctx: ToolContext) -> dict:
    top_n = int(ctx.input.get("top_n") or ctx.top_n or 5)
    return analyst_engine.review_prior(ctx.prior, top_n=top_n)


def analyst_forecast(ctx: ToolContext) -> dict:
    result = analyst_engine.forecast_files(_paths(ctx, {"xlsx", "csv"}))
    return _attach_reports(ctx, result, "forecast")


def analyst_profile(ctx: ToolContext) -> dict:
    return analyst_engine.profile_files(_paths(ctx, {"xlsx", "csv"}))


def documents_qa(ctx: ToolContext) -> dict:
    return document_engine.answer_documents(ctx.files, ctx.instruction)


def research(ctx: ToolContext) -> dict:
    import re

    supplied = ctx.input.get("source_urls") if isinstance(ctx.input.get("source_urls"), list) else []
    urls = supplied or re.findall(r"https?://[^\s,]+", ctx.instruction)
    result = research_engine.investigate(ctx.instruction, urls)
    if result.get("ok") and "compan" in ctx.instruction.lower():
        observed = len((result.get("tables") or [{}, {}])[-1].get("rows") or [])
        if observed < ctx.top_n:
            note = (
                f"The question asks about {ctx.top_n} names. {observed} source title(s) were retrieved, "
                "so the list was not padded."
            )
            result["warnings"] = [note] + list(result.get("warnings") or [])
            result["narrative"] = f"{result['narrative']}\n\n{note}"
    return _attach_reports(ctx, result, "research-digest")


def email_review(ctx: ToolContext) -> dict:
    if ctx.input.get("compose"):
        priors = [value for value in ctx.prior.values() if isinstance(value, dict)]
        return email_engine.compose_management_email(priors, ctx.memory, ctx.instruction)
    if ctx.emails:
        messages = ctx.emails
        origin = "the connected mailbox"
    else:
        messages = email_engine.load_messages_from_files(ctx.files)
        origin = "uploaded email files"
    if not messages:
        detail = ctx.email_error or "No mailbox is connected and no email file was attached."
        return fail("Email review", f"{detail} Nothing was read and no messages were invented.")
    result = email_engine.review_messages(messages, origin=origin)
    if ctx.email_error and ctx.emails is None:
        result["warnings"] = [ctx.email_error] + list(result.get("warnings") or [])
    return result


def _draft_payload(ctx: ToolContext) -> dict:
    if ctx.edited_payload:
        return ctx.edited_payload
    for output in ctx.prior.values():
        drafts = ((output or {}).get("signals") or {}).get("drafts") or []
        if drafts:
            draft = drafts[0]
            return {
                "to": draft.get("to") or draft.get("from") or "",
                "subject": draft.get("draft_subject") or draft.get("subject") or "Message",
                "body": draft.get("draft_body") or draft.get("body") or "",
            }
    return {"to": "", "subject": "", "body": ""}


def email_send(ctx: ToolContext) -> dict:
    payload = _draft_payload(ctx)
    preview = {"to": payload.get("to", ""), "subject": payload.get("subject", ""), "body": payload.get("body", "")}
    result = blank_result("Send email")
    if ctx.approval_status == "rejected":
        return fail("Send email", "The email was rejected and was not sent.")
    if ctx.approval_status != "approved":
        result["ok"] = False
        result["awaiting_approval"] = True
        result["approval"] = {
            "action_type": "email.send",
            "title": f"Send one email to {preview['to'] or 'an unspecified recipient'}",
            "details": preview,
            "consequences": "One email will be sent from the connected mailbox after approval. Bulk sending is disabled. Nothing has been sent.",
        }
        result["narrative"] = "Waiting for approval. Nothing has been sent."
        result["signals"] = {"drafts": [preview]}
        return result
    try:
        preview["to"] = email_engine.single_recipient(str(preview["to"]))
    except ValueError as exc:
        return fail("Send email", str(exc))
    result["perform_side_effect"] = "email.send"
    result["side_effect_payload"] = preview
    result["narrative"] = "Approved. The mailbox provider has not been called yet."
    return result


def calendar_create(ctx: ToolContext) -> dict:
    payload = ctx.edited_payload or {
        "title": "Follow-up from Workmate",
        "start": "",
        "end": "",
        "body": ctx.instruction[:500],
    }
    result = blank_result("Create calendar event")
    if ctx.approval_status == "rejected":
        return fail("Create calendar event", "The calendar event was rejected and was not created.")
    if ctx.approval_status != "approved":
        result["ok"] = False
        result["awaiting_approval"] = True
        result["approval"] = {
            "action_type": "calendar.create",
            "title": "Create one calendar event",
            "details": payload,
            "consequences": "One event will be created on the connected calendar after approval. Nothing has been created.",
        }
        result["narrative"] = "Waiting for approval. No calendar event has been created."
        return result
    if not payload.get("start") or not payload.get("end"):
        return fail("Create calendar event", "A start and end time are required. Edit the approval before accepting it.")
    result["perform_side_effect"] = "calendar.create"
    result["side_effect_payload"] = payload
    result["narrative"] = "Approved. The calendar provider has not been called yet."
    return result


def slack_post(ctx: ToolContext) -> dict:
    payload = ctx.edited_payload or {"channel": "", "text": ctx.instruction[:500]}
    result = blank_result("Post to Slack")
    if ctx.approval_status == "rejected":
        return fail("Post to Slack", "The Slack message was rejected and was not posted.")
    if ctx.approval_status != "approved":
        result["ok"] = False
        result["awaiting_approval"] = True
        result["approval"] = {
            "action_type": "slack.post",
            "title": "Post one Slack message",
            "details": payload,
            "consequences": "One message will be posted to the named channel after approval. Nothing has been posted.",
        }
        result["narrative"] = "Waiting for approval. Nothing has been posted."
        return result
    if not payload.get("channel") or not payload.get("text"):
        return fail("Post to Slack", "A channel and message are required. Edit the approval before accepting it.")
    result["perform_side_effect"] = "slack.post"
    result["side_effect_payload"] = payload
    result["narrative"] = "Approved. Slack has not been called yet."
    return result


def consolidate(ctx: ToolContext) -> dict:
    sections = []
    for key, output in ctx.prior.items():
        if not isinstance(output, dict) or key == "consolidate":
            continue
        sections.append(
            {
                "title": output.get("title") or key,
                "narrative": output.get("narrative") or output.get("error") or "",
                "metrics": output.get("metrics") or [],
                "tables": output.get("tables") or [],
                "charts": output.get("charts") or [],
                "methodology": output.get("methodology") or [],
                "assumptions": output.get("assumptions") or [],
                "warnings": output.get("warnings") or [],
                "sources": output.get("sources") or [],
                "error": output.get("error"),
            }
        )
    facts = {"objective": ctx.instruction, "sections": [{"title": section["title"], "metrics": section["metrics"], "error": section["error"]} for section in sections]}
    narrative = template_narrative(ctx.instruction, sections)
    source = "template"
    warnings = []
    model_text = narrate_with_model(ctx.system_instructions or "You are the Workmate Orchestrator.", facts)
    if model_text:
        grounded, unknown = numbers_are_grounded(model_text, facts)
        if grounded:
            narrative = model_text
            source = "model"
        else:
            warnings.append(
                "The model summary introduced numbers that were not in the calculations ("
                + ", ".join(str(number) for number in unknown[:6])
                + "), so the template summary was kept."
            )
    result = blank_result("Final deliverable")
    result["narrative"] = narrative
    result["metrics"] = [item for section in sections for item in section["metrics"]][:16]
    result["tables"] = [grid for section in sections for grid in section["tables"]][:6]
    result["charts"] = [chart for section in sections for chart in section["charts"]][:4]
    result["sources"] = [source_item for section in sections for source_item in section["sources"]][:12]
    result["methodology"] = ["The summary copies figures from specialist outputs."] + [note for section in sections for note in section["methodology"]][:12]
    result["assumptions"] = [note for section in sections for note in section["assumptions"]][:12]
    result["warnings"] = warnings + [note for section in sections for note in section["warnings"]][:12]
    result["signals"] = {"narrative_source": source}
    result["narrative_source"] = source
    if not sections:
        result["narrative"] = "No specialist output was available to assemble."
    return _attach_reports(ctx, result, "management-summary")


def clarify(ctx: ToolContext) -> dict:
    result = blank_result("Clarification")
    result["narrative"] = (
        "The instruction did not map to a specialist. Ask for finance, operational reporting, HR, projects, research, or email, "
        "and attach the file or mailbox to use."
    )
    result["ok"] = True
    _ = ctx
    return result


TOOLS = {
    "finance.analyse_expenses": finance_analyse,
    "mis.operational_report": mis_report,
    "hr.attendance_report": hr_report,
    "project.status_report": project_report,
    "analyst.review": analyst_review,
    "analyst.forecast": analyst_forecast,
    "analyst.profile": analyst_profile,
    "documents.qa": documents_qa,
    "research.investigate": research,
    "email.review_and_draft": email_review,
    "email.send": email_send,
    "calendar.create": calendar_create,
    "slack.post": slack_post,
    "manager.consolidate": consolidate,
    "manager.clarify": clarify,
}


def execute_tool(name: str, ctx: ToolContext) -> dict:
    function = TOOLS.get(name)
    if function is None:
        return fail(name, f"{name} is not a registered tool.")
    try:
        return function(ctx)
    except ValueError as exc:
        return fail(name, str(exc))
    except Exception:
        logger.exception("Tool %s failed", name)
        return fail(name, "The tool failed unexpectedly. The server log has the detail.", retryable=True)
