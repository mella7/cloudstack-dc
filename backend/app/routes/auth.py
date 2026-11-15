from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, metrics, pipeline, policy
from ..db import get_db
from ..deps import current_user
from ..models import User
from ..schema import LoginRequest, SshKeyRequest
from ..security import issue_token, verify_password

router = APIRouter(tags=["auth"])

# Failed logins per (client, username). In memory, so per process: enough to
# slow down guessing in a lab, not a substitute for the IdP's own controls.
_FAILURES: dict[tuple[str, str], deque[float]] = defaultdict(deque)
MAX_FAILURES, WINDOW_SECONDS = 5, 300


def _throttled(key: tuple[str, str]) -> bool:
    recent = _FAILURES[key]
    while recent and time.monotonic() - recent[0] > WINDOW_SECONDS:
        recent.popleft()
    return len(recent) >= MAX_FAILURES


@router.post("/auth/login")
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)):
    key = (request.client.host if request.client else "?", body.username)
    if _throttled(key):
        raise HTTPException(429, "too many failed attempts, wait a few minutes")
    user = db.scalars(select(User).where(User.username == body.username)).first()
    # Verify against a dummy hash when the user is unknown, so the response
    # time does not reveal which usernames exist.
    stored = user.password_hash if user else "scrypt$00$00"
    if not verify_password(body.password, stored) or user is None:
        _FAILURES[key].append(time.monotonic())
        metrics.LOGINS.labels("failed").inc()
        raise HTTPException(401, "wrong username or password")
    _FAILURES.pop(key, None)
    metrics.LOGINS.labels("ok").inc()
    audit.record(db, user.username, "auth.login")
    db.commit()
    return {"token": issue_token(user.username, user.role), "user": user.public()}


def _me(db: Session, user: User) -> dict:
    return {
        **user.public(),
        "usage": pipeline.usage_elsewhere(db, user.username, None),
        "quota": policy.quota_for(user.role),
    }


@router.get("/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _me(db, user)


@router.put("/me/ssh-key")
def set_ssh_key(body: SshKeyRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    user.ssh_public_key = body.public_key
    audit.record(db, user.username, "profile.ssh_key", set=bool(body.public_key))
    db.commit()
    return _me(db, user)
