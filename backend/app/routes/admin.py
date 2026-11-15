from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import metrics, pipeline, policy
from ..config import get_settings
from ..db import get_db
from ..deps import current_user, instructor
from ..models import AuditEvent, Job, Project, User

router = APIRouter(tags=["operations"])


@router.get("/health")
def health():
    s = get_settings()
    return {"status": "ok", "dry_run": s.dry_run, "zone": s.zone, "identity_mode": s.identity_mode}


@router.get("/metrics")
def prometheus(authorization: str | None = Header(default=None)):
    token = get_settings().metrics_token
    if token and authorization != f"Bearer {token}":
        raise HTTPException(401, "metrics token required")
    return Response(metrics.render(), media_type="text/plain; version=0.0.4")


@router.get("/audit")
def audit_log(
    project_id: str | None = None, limit: int = 100, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    """Students see events on their own projects and their own actions.
    Instructors see everything."""
    stmt = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(min(limit, 500))
    if project_id:
        stmt = stmt.where(AuditEvent.project_id == project_id)
    if user.role != "instructor":
        mine = select(Project.id).where(Project.owner == user.username)
        stmt = stmt.where(or_(AuditEvent.actor == user.username, AuditEvent.project_id.in_(mine)))
    return [e.as_dict() for e in db.scalars(stmt)]


@router.get("/admin/overview")
def overview(_: User = Depends(instructor), db: Session = Depends(get_db)):
    users = []
    for u in db.scalars(select(User).order_by(User.username)):
        users.append(
            {
                "username": u.username,
                "role": u.role,
                "cloudstack_account": u.cs_account or None,
                "usage": pipeline.usage_elsewhere(db, u.username, None),
                "quota": policy.quota_for(u.role),
            }
        )
    by_status = dict(db.execute(select(Project.status, func.count()).group_by(Project.status)).all())
    job_results = dict(db.execute(select(Job.status, func.count()).group_by(Job.status)).all())
    return {"users": users, "projects": by_status, "jobs": job_results}
