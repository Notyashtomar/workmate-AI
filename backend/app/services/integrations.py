"""External system connectors.

OAuth tokens are encrypted at rest. A missing client id, secret, or encryption
key is returned as configuration_required. Calls are not simulated.
"""

from __future__ import annotations

import base64
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlparse

import httpx
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import decrypt_secret, encrypt_secret
from app.models import Integration, utcnow

CATALOG = [
    {
        "provider": "google",
        "name": "Google Workspace",
        "group": "Productivity",
        "capabilities": ["Gmail", "Google Calendar", "Google Drive"],
        "env": ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "TOKEN_ENCRYPTION_KEY"],
    },
    {
        "provider": "microsoft",
        "name": "Microsoft 365",
        "group": "Productivity",
        "capabilities": ["Outlook", "Microsoft Calendar", "OneDrive"],
        "env": ["MICROSOFT_CLIENT_ID", "MICROSOFT_CLIENT_SECRET", "TOKEN_ENCRYPTION_KEY"],
    },
    {
        "provider": "slack",
        "name": "Slack",
        "group": "Communication",
        "capabilities": ["Read channel list", "Post one approved message"],
        "env": ["SLACK_CLIENT_ID", "SLACK_CLIENT_SECRET", "TOKEN_ENCRYPTION_KEY"],
    },
    {
        "provider": "web_search",
        "name": "Web search",
        "group": "Research",
        "capabilities": ["Tavily when configured", "DuckDuckGo HTML as a best-effort public fallback"],
        "env": ["TAVILY_API_KEY"],
    },
    {
        "provider": "postgresql",
        "name": "External PostgreSQL",
        "group": "Data",
        "capabilities": ["Read-only saved SELECT"],
        "env": ["TOKEN_ENCRYPTION_KEY"],
    },
]

GOOGLE_SCOPES = [
    "openid",
    "email",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/drive.readonly",
]
MICROSOFT_SCOPES = ["openid", "email", "offline_access", "User.Read", "Mail.Read", "Mail.Send", "Calendars.ReadWrite", "Files.Read.All"]
SLACK_SCOPES = ["channels:read", "chat:write", "users:read"]
BANNED_SQL = re.compile(r"\b(insert|update|delete|drop|alter|create|grant|revoke|copy|truncate|vacuum|into|call|execute)\b", re.I)


class ConfigurationError(RuntimeError):
    def __init__(self, message: str, missing: list[str]):
        super().__init__(message)
        self.missing = missing


def missing_env(provider: str) -> list[str]:
    settings = get_settings()
    values = {
        "GOOGLE_CLIENT_ID": settings.google_client_id,
        "GOOGLE_CLIENT_SECRET": settings.google_client_secret,
        "MICROSOFT_CLIENT_ID": settings.microsoft_client_id,
        "MICROSOFT_CLIENT_SECRET": settings.microsoft_client_secret,
        "SLACK_CLIENT_ID": settings.slack_client_id,
        "SLACK_CLIENT_SECRET": settings.slack_client_secret,
        "TOKEN_ENCRYPTION_KEY": settings.token_encryption_key,
        "TAVILY_API_KEY": settings.tavily_api_key,
    }
    item = next(entry for entry in CATALOG if entry["provider"] == provider)
    return [name for name in item["env"] if not values.get(name)]


def authorization_url(provider: str, state: str) -> str:
    missing = missing_env(provider)
    if missing:
        raise ConfigurationError("This integration needs configuration before it can connect.", missing)
    settings = get_settings()
    if provider == "google":
        query = urlencode(
            {
                "client_id": settings.google_client_id,
                "redirect_uri": settings.google_redirect_uri,
                "response_type": "code",
                "scope": " ".join(GOOGLE_SCOPES),
                "access_type": "offline",
                "prompt": "consent",
                "state": state,
            }
        )
        return f"https://accounts.google.com/o/oauth2/v2/auth?{query}"
    if provider == "microsoft":
        query = urlencode(
            {
                "client_id": settings.microsoft_client_id,
                "redirect_uri": settings.microsoft_redirect_uri,
                "response_type": "code",
                "scope": " ".join(MICROSOFT_SCOPES),
                "state": state,
            }
        )
        return f"https://login.microsoftonline.com/common/oauth2/v2.0/authorize?{query}"
    if provider == "slack":
        query = urlencode(
            {
                "client_id": settings.slack_client_id,
                "redirect_uri": settings.slack_redirect_uri,
                "scope": ",".join(SLACK_SCOPES),
                "state": state,
            }
        )
        return f"https://slack.com/oauth/v2/authorize?{query}"
    raise ConfigurationError("That provider does not use OAuth.", [])


def _exchange(provider: str, code: str) -> dict:
    settings = get_settings()
    if provider == "google":
        response = httpx.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": settings.google_redirect_uri,
                "grant_type": "authorization_code",
            },
            timeout=20,
        )
    elif provider == "microsoft":
        response = httpx.post(
            "https://login.microsoftonline.com/common/oauth2/v2.0/token",
            data={
                "code": code,
                "client_id": settings.microsoft_client_id,
                "client_secret": settings.microsoft_client_secret,
                "redirect_uri": settings.microsoft_redirect_uri,
                "grant_type": "authorization_code",
            },
            timeout=20,
        )
    elif provider == "slack":
        response = httpx.post(
            "https://slack.com/api/oauth.v2.access",
            data={
                "code": code,
                "client_id": settings.slack_client_id,
                "client_secret": settings.slack_client_secret,
                "redirect_uri": settings.slack_redirect_uri,
            },
            timeout=20,
        )
    else:
        raise ConfigurationError("Unsupported provider.", [])
    response.raise_for_status()
    payload = response.json()
    if provider == "slack" and not payload.get("ok"):
        raise RuntimeError(payload.get("error") or "Slack did not return a token.")
    return payload


def _account_email(provider: str, token: str, payload: dict) -> str:
    if provider == "slack":
        return ((payload.get("team") or {}).get("name") or "") + " / " + ((payload.get("authed_user") or {}).get("id") or "")
    headers = {"Authorization": f"Bearer {token}"}
    if provider == "google":
        response = httpx.get("https://www.googleapis.com/oauth2/v2/userinfo", headers=headers, timeout=20)
    else:
        response = httpx.get("https://graph.microsoft.com/v1.0/me", headers=headers, timeout=20)
    response.raise_for_status()
    body = response.json()
    return body.get("email") or body.get("mail") or body.get("userPrincipalName") or ""


def save_oauth(db: Session, organisation_id: str, provider: str, code: str) -> Integration:
    payload = _exchange(provider, code)
    if provider == "slack":
        access = payload.get("access_token") or (payload.get("authed_user") or {}).get("access_token")
        refresh = None
        scope = payload.get("scope", "")
        expires_at = None
    else:
        access = payload.get("access_token")
        refresh = payload.get("refresh_token")
        scope = payload.get("scope", "")
        expires_in = int(payload.get("expires_in") or 3600)
        expires_at = (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat()
    if not access:
        raise RuntimeError("The provider did not return an access token.")
    email = _account_email(provider, access, payload)
    secret = {"access_token": access, "refresh_token": refresh, "expires_at": expires_at, "scope": scope}
    row = db.query(Integration).filter_by(organisation_id=organisation_id, provider=provider).one_or_none()
    if row is None:
        row = Integration(organisation_id=organisation_id, provider=provider)
        db.add(row)
    row.status = "connected"
    row.scopes = [item for item in re.split(r"[\s,]+", scope) if item]
    row.account_email = email
    row.token_encrypted = encrypt_secret(secret)
    row.last_error = None
    row.last_sync_at = utcnow()
    return row


def disconnect(db: Session, organisation_id: str, provider: str) -> None:
    row = db.query(Integration).filter_by(organisation_id=organisation_id, provider=provider).one_or_none()
    if row is None:
        return
    row.status = "disconnected"
    row.token_encrypted = None
    row.scopes = []
    row.account_email = None
    row.config = {} if provider == "postgresql" else row.config


def _load_secret(db: Session, organisation_id: str, provider: str) -> tuple[Integration, dict]:
    row = db.query(Integration).filter_by(organisation_id=organisation_id, provider=provider, status="connected").one_or_none()
    if row is None or not row.token_encrypted:
        raise ConfigurationError(f"{provider} is not connected.", [])
    return row, decrypt_secret(row.token_encrypted)


def _refresh(provider: str, secret: dict) -> dict:
    settings = get_settings()
    refresh = secret.get("refresh_token")
    if not refresh:
        return secret
    expires_at = secret.get("expires_at")
    if expires_at:
        expiry = datetime.fromisoformat(expires_at)
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        if expiry > datetime.now(timezone.utc) + timedelta(seconds=60):
            return secret
    if provider == "google":
        response = httpx.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "refresh_token": refresh,
                "grant_type": "refresh_token",
            },
            timeout=20,
        )
    elif provider == "microsoft":
        response = httpx.post(
            "https://login.microsoftonline.com/common/oauth2/v2.0/token",
            data={
                "client_id": settings.microsoft_client_id,
                "client_secret": settings.microsoft_client_secret,
                "refresh_token": refresh,
                "grant_type": "refresh_token",
            },
            timeout=20,
        )
    else:
        return secret
    response.raise_for_status()
    payload = response.json()
    secret["access_token"] = payload.get("access_token", secret.get("access_token"))
    if payload.get("refresh_token"):
        secret["refresh_token"] = payload["refresh_token"]
    secret["expires_at"] = (datetime.now(timezone.utc) + timedelta(seconds=int(payload.get("expires_in") or 3600))).isoformat()
    return secret


def access_token(db: Session, organisation_id: str, provider: str) -> str:
    row, secret = _load_secret(db, organisation_id, provider)
    secret = _refresh(provider, secret)
    row.token_encrypted = encrypt_secret(secret)
    row.last_sync_at = utcnow()
    return secret["access_token"]


def list_messages(db: Session, organisation_id: str) -> tuple[list[dict], str]:
    google = db.query(Integration).filter_by(organisation_id=organisation_id, provider="google", status="connected").one_or_none()
    microsoft = db.query(Integration).filter_by(organisation_id=organisation_id, provider="microsoft", status="connected").one_or_none()
    if google is None and microsoft is None:
        raise ConfigurationError("Connect Gmail or Outlook before reading a live mailbox.", missing_env("google") or missing_env("microsoft"))
    if google is not None:
        token = access_token(db, organisation_id, "google")
        listed = httpx.get(
            "https://gmail.googleapis.com/gmail/v1/users/me/messages",
            params={"maxResults": 15, "q": "newer_than:30d"},
            headers={"Authorization": f"Bearer {token}"},
            timeout=20,
        )
        listed.raise_for_status()
        messages = []
        for item in (listed.json().get("messages") or [])[:10]:
            detail = httpx.get(
                f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{item['id']}",
                params={"format": "metadata", "metadataHeaders": ["From", "To", "Subject", "Date"]},
                headers={"Authorization": f"Bearer {token}"},
                timeout=20,
            )
            detail.raise_for_status()
            body = detail.json()
            headers = {header["name"].lower(): header["value"] for header in body.get("payload", {}).get("headers", [])}
            messages.append(
                {
                    "message_id": body.get("id"),
                    "from": headers.get("from", ""),
                    "to": headers.get("to", ""),
                    "subject": headers.get("subject", ""),
                    "date": headers.get("date", ""),
                    "body": body.get("snippet", ""),
                    "source": "gmail",
                }
            )
        google.last_sync_at = utcnow()
        return messages, "Gmail"
    token = access_token(db, organisation_id, "microsoft")
    response = httpx.get(
        "https://graph.microsoft.com/v1.0/me/messages",
        params={"$top": "10", "$select": "id,subject,from,toRecipients,receivedDateTime,bodyPreview"},
        headers={"Authorization": f"Bearer {token}"},
        timeout=20,
    )
    response.raise_for_status()
    messages = []
    for item in response.json().get("value") or []:
        sender = ((item.get("from") or {}).get("emailAddress") or {}).get("address", "")
        messages.append(
            {
                "message_id": item.get("id"),
                "from": sender,
                "to": ", ".join(entry.get("emailAddress", {}).get("address", "") for entry in item.get("toRecipients") or []),
                "subject": item.get("subject") or "",
                "date": item.get("receivedDateTime") or "",
                "body": item.get("bodyPreview") or "",
                "source": "outlook",
            }
        )
    if microsoft is not None:
        microsoft.last_sync_at = utcnow()
    return messages, "Outlook"


def send_email(db: Session, organisation_id: str, payload: dict) -> dict:
    from app.services.email_engine import single_recipient

    recipient = single_recipient(str(payload.get("to", "")))
    subject = str(payload.get("subject") or "")
    body = str(payload.get("body") or "")
    google = db.query(Integration).filter_by(organisation_id=organisation_id, provider="google", status="connected").one_or_none()
    microsoft = db.query(Integration).filter_by(organisation_id=organisation_id, provider="microsoft", status="connected").one_or_none()
    if google is None and microsoft is None:
        raise ConfigurationError("No mailbox is connected, so the approved email was not sent.", [])
    if google is not None:
        token = access_token(db, organisation_id, "google")
        raw = f"To: {recipient}\r\nSubject: {subject}\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n{body}"
        encoded = base64.urlsafe_b64encode(raw.encode("utf-8")).decode("utf-8")
        response = httpx.post(
            "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
            headers={"Authorization": f"Bearer {token}"},
            json={"raw": encoded},
            timeout=20,
        )
        response.raise_for_status()
        return {"provider": "gmail", "provider_id": response.json().get("id"), "to": recipient}
    token = access_token(db, organisation_id, "microsoft")
    response = httpx.post(
        "https://graph.microsoft.com/v1.0/me/sendMail",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "message": {
                "subject": subject,
                "body": {"contentType": "Text", "content": body},
                "toRecipients": [{"emailAddress": {"address": recipient}}],
            },
            "saveToSentItems": True,
        },
        timeout=20,
    )
    response.raise_for_status()
    return {"provider": "outlook", "provider_id": None, "to": recipient}


def create_event(db: Session, organisation_id: str, payload: dict) -> dict:
    google = db.query(Integration).filter_by(organisation_id=organisation_id, provider="google", status="connected").one_or_none()
    microsoft = db.query(Integration).filter_by(organisation_id=organisation_id, provider="microsoft", status="connected").one_or_none()
    event = {
        "summary": payload.get("title") or "Workmate event",
        "description": payload.get("body") or "",
        "start": {"dateTime": payload.get("start")},
        "end": {"dateTime": payload.get("end")},
    }
    if google is not None:
        token = access_token(db, organisation_id, "google")
        response = httpx.post(
            "https://www.googleapis.com/calendar/v3/calendars/primary/events",
            headers={"Authorization": f"Bearer {token}"},
            json=event,
            timeout=20,
        )
        response.raise_for_status()
        return {"provider": "google_calendar", "provider_id": response.json().get("id")}
    if microsoft is not None:
        token = access_token(db, organisation_id, "microsoft")
        response = httpx.post(
            "https://graph.microsoft.com/v1.0/me/events",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "subject": event["summary"],
                "body": {"contentType": "Text", "content": event["description"]},
                "start": {"dateTime": payload.get("start"), "timeZone": "UTC"},
                "end": {"dateTime": payload.get("end"), "timeZone": "UTC"},
            },
            timeout=20,
        )
        response.raise_for_status()
        return {"provider": "microsoft_calendar", "provider_id": response.json().get("id")}
    raise ConfigurationError("No calendar is connected, so the approved event was not created.", [])


def post_slack(db: Session, organisation_id: str, payload: dict) -> dict:
    token = access_token(db, organisation_id, "slack")
    response = httpx.post(
        "https://slack.com/api/chat.postMessage",
        headers={"Authorization": f"Bearer {token}"},
        json={"channel": payload.get("channel"), "text": payload.get("text")},
        timeout=20,
    )
    response.raise_for_status()
    body = response.json()
    if not body.get("ok"):
        raise RuntimeError(body.get("error") or "Slack rejected the message.")
    return {"provider": "slack", "provider_id": body.get("ts")}


def perform_side_effect(db: Session, organisation_id: str, action: str, payload: dict) -> dict:
    try:
        if action == "email.send":
            outcome = send_email(db, organisation_id, payload)
        elif action == "calendar.create":
            outcome = create_event(db, organisation_id, payload)
        elif action == "slack.post":
            outcome = post_slack(db, organisation_id, payload)
        else:
            return {"ok": False, "error": f"{action} is not an executable side effect.", "retryable": False}
    except ConfigurationError as exc:
        return {"ok": False, "error": str(exc), "retryable": False, "narrative": str(exc)}
    except Exception as exc:
        return {"ok": False, "error": f"The provider call failed: {exc}", "retryable": True, "narrative": f"The provider call failed: {exc}"}
    return {
        "ok": True,
        "narrative": f"The provider accepted the action ({outcome.get('provider')}).",
        "signals": outcome,
        "retryable": False,
    }


def assert_safe_select(sql: str) -> str:
    stripped = sql.strip()
    if not stripped.lower().startswith("select"):
        raise ValueError("Only a single SELECT statement is allowed.")
    if ";" in stripped or "--" in stripped or "/*" in stripped:
        raise ValueError("Comments and multiple statements are not allowed.")
    if BANNED_SQL.search(stripped):
        raise ValueError("That statement is not read-only.")
    if " limit " not in f" {stripped.lower()} ":
        stripped = f"{stripped} LIMIT 500"
    return stripped


def public_database_target(url: str) -> str:
    parsed = urlparse(url.replace("postgresql+psycopg", "postgresql"))
    return f"{parsed.hostname or 'database'}:{parsed.port or 5432}{parsed.path}"


def save_database(db: Session, organisation_id: str, connection_url: str) -> Integration:
    if not get_settings().encryption_configured:
        raise ConfigurationError("TOKEN_ENCRYPTION_KEY is required before a connection string can be stored.", ["TOKEN_ENCRYPTION_KEY"])
    engine_url = connection_url
    if engine_url.startswith("postgres://"):
        engine_url = "postgresql+psycopg://" + engine_url[len("postgres://") :]
    if engine_url.startswith("postgresql://") and "+psycopg" not in engine_url:
        engine_url = "postgresql+psycopg://" + engine_url[len("postgresql://") :]
    from sqlalchemy import create_engine

    engine = create_engine(engine_url, pool_pre_ping=True, connect_args={"options": "-c default_transaction_read_only=on"})
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    engine.dispose()
    row = db.query(Integration).filter_by(organisation_id=organisation_id, provider="postgresql").one_or_none()
    if row is None:
        row = Integration(organisation_id=organisation_id, provider="postgresql")
        db.add(row)
    row.status = "connected"
    row.token_encrypted = encrypt_secret({"url": engine_url})
    row.config = {"target": public_database_target(engine_url)}
    row.last_sync_at = utcnow()
    row.last_error = None
    return row


def run_saved_query(db: Session, organisation_id: str, sql: str) -> list[dict]:
    from sqlalchemy import create_engine

    _row, secret = _load_secret(db, organisation_id, "postgresql")
    statement = assert_safe_select(sql)
    engine = create_engine(secret["url"], pool_pre_ping=True, connect_args={"options": "-c default_transaction_read_only=on"})
    try:
        with engine.connect() as connection:
            result = connection.execute(text(statement))
            return [dict(row._mapping) for row in result.fetchmany(500)]
    finally:
        engine.dispose()
