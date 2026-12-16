"""Safe paths under the workspace storage directory."""

from __future__ import annotations

from pathlib import Path

from fastapi import HTTPException

from app.core.config import get_settings


def resolve_storage(relative: str) -> Path:
    root = get_settings().storage_path.resolve()
    path = (root / relative).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid file path.") from exc
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File not found.")
    return path
