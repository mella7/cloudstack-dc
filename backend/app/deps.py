from __future__ import annotations

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import Project, User
from .security import read_token

_bearer = HTTPBearer(auto_error=False)


def current_user(
    auth: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    """Swapping local accounts for your identity provider means replacing
    this one function with an OIDC token check. Nothing else reads the token."""
    if auth is None:
        raise HTTPException(401, "sign in first")
    try:
        claims = read_token(auth.credentials)
    except jwt.PyJWTError as exc:
        raise HTTPException(401, "session expired, sign in again") from exc
    user = db.scalars(select(User).where(User.username == claims.get("sub"))).first()
    if user is None:
        raise HTTPException(401, "account no longer exists")
    return user


def admin_only(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(403, "admins only")
    return user


def project_for(db: Session, project_id: str, user: User) -> Project:
    """Owners see their own projects, admins see everything. A project
    that exists but is not yours is reported as missing, not forbidden, so
    ids cannot be probed."""
    project = db.get(Project, project_id)
    if project is None or (project.owner != user.username and user.role != "admin"):
        raise HTTPException(404, "project not found")
    return project
