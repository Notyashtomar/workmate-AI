"""Password hashing, session tokens, and field encryption."""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def validate_password_strength(password: str) -> str | None:
    if len(password) < 10:
        return "Use at least 10 characters."
    if not any(character.isalpha() for character in password):
        return "Include at least one letter."
    if not any(character.isdigit() for character in password):
        return "Include at least one number."
    return None


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def encode_jwt(payload: dict[str, Any], expires_delta: timedelta) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    body = {**payload, "iat": int(now.timestamp()), "exp": int((now + expires_delta).timestamp())}
    return jwt.encode(body, settings.secret_key, algorithm="HS256")


def decode_jwt(token: str) -> dict[str, Any]:
    settings = get_settings()
    return jwt.decode(token, settings.secret_key, algorithms=["HS256"])


def create_access_token(user_id: str, organisation_id: str | None) -> str:
    settings = get_settings()
    return encode_jwt(
        {"sub": user_id, "org": organisation_id, "type": "access"},
        timedelta(minutes=settings.access_token_minutes),
    )


def create_oauth_state(user_id: str, organisation_id: str, provider: str) -> str:
    return encode_jwt(
        {"sub": user_id, "org": organisation_id, "provider": provider, "type": "oauth_state"},
        timedelta(minutes=10),
    )


def encrypt_secret(payload: dict[str, Any]) -> str:
    settings = get_settings()
    if not settings.encryption_configured:
        raise RuntimeError("TOKEN_ENCRYPTION_KEY is not configured.")
    key = settings.token_encryption_key or ""
    cipher = Fernet(key.encode("utf-8"))
    return cipher.encrypt(json.dumps(payload).encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> dict[str, Any]:
    settings = get_settings()
    if not settings.encryption_configured:
        raise RuntimeError("TOKEN_ENCRYPTION_KEY is not configured.")
    key = settings.token_encryption_key or ""
    cipher = Fernet(key.encode("utf-8"))
    try:
        raw = cipher.decrypt(ciphertext.encode("utf-8"))
    except InvalidToken as exc:
        raise RuntimeError("Stored credentials could not be decrypted.") from exc
    return json.loads(raw.decode("utf-8"))
