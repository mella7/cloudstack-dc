from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select

from . import clouds, db
from .config import get_settings
from .models import User
from .routes import admin, auth, catalog, jobs, projects, vms
from .routes import clouds as cloud_routes
from .security import hash_password
from .worker import Worker

DEMO_USERS = (("alice", "member"), ("bob", "member"), ("carol", "admin"))


def seed_demo_users() -> None:
    """Three throwaway accounts whose password is their username. Only ever
    created when SEED_DEMO_USERS is on, which assert_safe() forbids against
    a real cluster."""
    with db.session() as s:
        for username, role in DEMO_USERS:
            if not s.scalars(select(User).where(User.username == username)).first():
                s.add(User(username=username, role=role, password_hash=hash_password(username)))


@asynccontextmanager
async def lifespan(app: FastAPI):
    get_settings.cache_clear()
    settings = get_settings()
    settings.assert_safe()
    os.makedirs(settings.workspace_root, exist_ok=True)
    db.init_db()
    with db.session() as s:
        clouds.sync_builtin(s, settings)
    if settings.seed_demo_users:
        seed_demo_users()

    worker, task = None, None
    if settings.worker_enabled:
        worker = Worker()
        task = asyncio.create_task(worker.run_forever())
    yield
    if worker and task:
        worker.stop()
        await task


app = FastAPI(
    title="cloudstack-dc",
    version="2.0.0",
    description="Self-service infrastructure with plan review and guardrails, on your own cloud.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def readable_validation(_: Request, exc: RequestValidationError):
    """One sentence a person can act on, instead of a nested error list."""
    messages = []
    for err in exc.errors():
        msg = err["msg"].removeprefix("Value error, ")
        field = next((str(p) for p in reversed(err["loc"]) if isinstance(p, str) and p not in ("body", "topology")), "")
        messages.append(msg if err["type"] == "value_error" or not field else f"{field}: {msg}")
    return JSONResponse({"detail": "; ".join(messages)}, status_code=422)


for module in (auth, catalog, projects, jobs, vms, admin, cloud_routes):
    app.include_router(module.router)
