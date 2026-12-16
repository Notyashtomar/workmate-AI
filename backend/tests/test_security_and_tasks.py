from pathlib import Path

from openpyxl import Workbook

from app.agents.orchestrator import run_task
from app.agents.tools import ToolContext, email_send
from app.services.research_engine import assert_public_url
from app.services.sample_data import november_station_rows, october_station_rows


def test_private_urls_are_blocked():
    for url in ("http://127.0.0.1/secret", "http://169.254.169.254/", "file:///etc/passwd", "http://localhost/admin"):
        try:
            assert_public_url(url)
        except ValueError:
            continue
        raise AssertionError(f"{url} was allowed")


def test_email_send_requires_approval():
    context = ToolContext(
        organisation_id="org",
        organisation_name="Helios",
        instruction="Send the reply",
        storage_dir=".",
        subtask_id="sub",
        prior={"email": {"signals": {"drafts": [{"to": "ops@example.com", "draft_subject": "Re: Invoice", "draft_body": "Confirmed."}]}}},
        approval_status=None,
    )
    waiting = email_send(context)
    assert waiting["awaiting_approval"] is True
    assert waiting.get("perform_side_effect") is None
    context.approval_status = "approved"
    approved = email_send(context)
    assert approved["perform_side_effect"] == "email.send"
    assert approved["narrative"].startswith("Approved")
    context.approval_status = "rejected"
    rejected = email_send(context)
    assert rejected["ok"] is False
    assert "not sent" in rejected["error"]


def _sheet(path: Path, rows: list[dict]) -> None:
    book = Workbook()
    sheet = book.active
    headers = list(rows[0].keys())
    sheet.append(headers)
    for row in rows:
        sheet.append([row[header] for header in headers])
    book.save(path)


def test_tenant_isolation_and_operational_task(api, tmp_path: Path):
    owner = api.register("owner@example.com", "Helios")
    other = api.client
    second = type(api)(other)
    second.register("other@example.com", "Other Air")
    october = tmp_path / "october.xlsx"
    november = tmp_path / "november.xlsx"
    _sheet(october, october_station_rows())
    _sheet(november, november_station_rows())
    file_ids = []
    for path, tag in ((october, "operations"), (november, "operations")):
        with path.open("rb") as handle:
            response = api.request("POST", "/api/files", files={"file": (path.name, handle, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}, data={"tags": tag})
        assert response.status_code == 200, response.text
        file_ids.append(response.json()["id"])
    hidden = second.request("GET", "/api/files")
    assert hidden.status_code == 200
    assert hidden.json() == []
    created = api.request(
        "POST",
        "/api/tasks",
        json={
            "instruction": "Analyse the two uploaded monthly operational reports. Compare flight volumes across stations, calculate operational KPIs, identify the five stations with the largest deviations, prepare an Excel report and generate a management summary.",
            "file_ids": file_ids,
        },
    )
    assert created.status_code == 200, created.text
    task_id = created.json()["id"]
    forbidden = second.request("GET", f"/api/tasks/{task_id}")
    assert forbidden.status_code == 404
    run_task(task_id)
    finished = api.request("GET", f"/api/tasks/{task_id}")
    body = finished.json()
    assert body["status"] == "completed", body
    assert body["planner"] == "rule"
    mis = next(step for step in body["subtasks"] if step["tool_name"] == "mis.operational_report")
    assert mis["output"]["signals"]["top_entities"] == ["GOI", "CCU", "JAI", "AMD", "PNQ"]
    assert body["documents"]
    assert any(document["kind"] == "xlsx" for document in body["documents"])
    assert any(document["kind"] == "pdf" for document in body["documents"])


def test_delete_requires_approval_and_separation_of_duties(api, tmp_path: Path):
    api.register("owner2@example.com", "Helios Two")
    path = tmp_path / "note.txt"
    path.write_text("hello", encoding="utf-8")
    with path.open("rb") as handle:
        uploaded = api.request("POST", "/api/files", files={"file": ("note.txt", handle, "text/plain")})
    assert uploaded.status_code == 200, uploaded.text
    file_id = uploaded.json()["id"]
    requested = api.request("POST", f"/api/files/{file_id}/delete-request")
    approval_id = requested.json()["approval_id"]
    added = api.request(
        "POST",
        "/api/members",
        json={"email": "manager2@example.com", "full_name": "Mina Manager", "role": "manager", "password": "Workmate-19"},
    )
    assert added.status_code == 200, added.text
    blocked = api.request("POST", f"/api/approvals/{approval_id}/decide", json={"decision": "approved"})
    assert blocked.status_code == 403
    manager = type(api)(api.client)
    signed = manager.request("POST", "/api/auth/login", json={"email": "manager2@example.com", "password": "Workmate-19"})
    assert signed.status_code == 200, signed.text
    manager.token = signed.json()["access_token"]
    decided = manager.request("POST", f"/api/approvals/{approval_id}/decide", json={"decision": "approved"})
    assert decided.status_code == 200, decided.text
    missing = api.request("GET", f"/api/files/{file_id}")
    assert missing.status_code == 404
