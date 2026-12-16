"""WORKMATE AI API."""

from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager

from alembic import command
from alembic.config import Config
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import router
from app.core.config import BACKEND_ROOT, get_settings
from app.core.database import Base, engine, session_scope
from app.core.rate_limit import client_key, enforce
from app.services.seed import ensure_foundation, seed_demo
from app.worker import worker_loop

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)


def _migrate() -> None:
    configuration = Config(str(BACKEND_ROOT / "alembic.ini"))
    command.upgrade(configuration, "head")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    settings.storage_path.mkdir(parents=True, exist_ok=True)
    if settings.environment == "test" or engine.dialect.name == "sqlite":
        Base.metadata.create_all(bind=engine)
    else:
        _migrate()
    with session_scope() as db:
        ensure_foundation(db)
        if settings.demo_seed and settings.environment != "test":
            seed_demo(db)
    stop = threading.Event()
    thread = None
    if settings.embedded_worker and settings.environment != "test":
        thread = threading.Thread(target=worker_loop, args=(stop,), name="workmate-worker", daemon=True)
        thread.start()
    yield
    stop.set()
    if thread is not None:
        thread.join(timeout=2)


app = FastAPI(title="WORKMATE AI", version="0.1.0", lifespan=lifespan)
settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list or [settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def protect_requests(request: Request, call_next):
    if request.url.path.startswith("/api") and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        has_cookie = "wm_access" in request.cookies or "wm_refresh" in request.cookies
        if has_cookie and request.headers.get("x-workmate-request") != "1" and not request.url.path.endswith("/callback"):
            return JSONResponse(status_code=403, content={"detail": "Missing request header."})
        if request.url.path not in {"/api/health"}:
            try:
                enforce(client_key(request, "api"), 180, 60)
            except HTTPException as exc:
                return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    return await call_next(request)


app.include_router(router, prefix="/api")
