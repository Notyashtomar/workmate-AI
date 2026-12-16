"""Authenticated organisation context."""

from __future__ import annotations

from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import decode_jwt
from app.models import Membership, Organisation, User


@dataclass
class Context:
    db: Session
    user: User
    organisation: Organisation
    membership: Membership
    permissions: set[str]


def _token(request: Request) -> str:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header.split(" ", 1)[1].strip()
    cookie = request.cookies.get("wm_access")
    if cookie:
        return cookie
    raise HTTPException(status_code=401, detail="Sign in required.")


def get_context(request: Request, db: Session = Depends(get_db)) -> Context:
    try:
        payload = decode_jwt(_token(request))
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="Sign in required.") from exc
    if payload.get("type") != "access":
        raise HTTPException(status_code=401, detail="Sign in required.")
    user = db.get(User, payload.get("sub"))
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="Sign in required.")
    organisation_id = request.headers.get("x-organisation-id") or payload.get("org")
    membership = db.scalar(
        select(Membership).where(Membership.user_id == user.id, Membership.organisation_id == organisation_id)
    )
    if membership is None:
        membership = db.scalar(select(Membership).where(Membership.user_id == user.id))
    if membership is None:
        raise HTTPException(status_code=403, detail="You do not belong to a workspace.")
    organisation = db.get(Organisation, membership.organisation_id)
    if organisation is None:
        raise HTTPException(status_code=403, detail="Workspace not found.")
    permissions = {link.permission.key for link in membership.role.permissions if link.permission is not None}
    return Context(db=db, user=user, organisation=organisation, membership=membership, permissions=permissions)


def require(permission: str):
    def dependency(context: Context = Depends(get_context)) -> Context:
        if permission not in context.permissions:
            raise HTTPException(status_code=403, detail="You do not have permission for that action.")
        return context

    return dependency
