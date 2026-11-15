from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from .. import audit, jobs, logs
from ..db import get_db
from ..deps import current_user, project_for
from ..models import Job, Project, User

router = APIRouter(prefix="/jobs", tags=["jobs"])


def _job(db: Session, job_id: str, user: User) -> tuple[Job, Project]:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "run not found")
    return job, project_for(db, job.project_id, user)


@router.get("/{job_id}")
def get_job(job_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _job(db, job_id, user)[0].as_dict()


@router.post("/{job_id}/approve")
def approve(job_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    job, project = _job(db, job_id, user)
    if not jobs.move(db, job.id, "awaiting_approval", "approved"):
        raise HTTPException(409, "this plan is not waiting for approval")
    project.status = "destroying" if job.kind == "destroy" else "applying"
    audit.record(db, user.username, "plan.approved", project.id, job=job.id, sha256=job.plan_sha256[:12])
    db.commit()
    db.refresh(job)
    return job.as_dict()


@router.post("/{job_id}/cancel")
def cancel(job_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    job, project = _job(db, job_id, user)
    if not (jobs.move(db, job.id, "awaiting_approval", "cancelled") or jobs.move(db, job.id, "queued", "cancelled")):
        raise HTTPException(409, "this run can no longer be cancelled")
    # Nothing was applied, so the project goes back to what the cluster has.
    if project.applied_topology:
        project.topology = project.applied_topology
        project.status = "running"
    else:
        project.status = "draft"
    audit.record(db, user.username, "plan.cancelled", project.id, job=job.id)
    db.commit()
    db.refresh(job)
    return job.as_dict()


@router.get("/{job_id}/logs")
def get_logs(job_id: str, after: int = 0, user: User = Depends(current_user), db: Session = Depends(get_db)):
    job, _ = _job(db, job_id, user)
    return [{"seq": line.seq, "text": line.text} for line in logs.read(job.id, after)]


@router.get("/{job_id}/stream")
async def stream(
    job_id: str,
    last_event_id: str | None = Header(default=None),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Server-sent events. Each log line carries its sequence number as the
    event id, and a client that reconnects with Last-Event-ID gets only what
    it missed."""
    job, _ = _job(db, job_id, user)
    after = int(last_event_id) if last_event_id and last_event_id.isdigit() else 0
    return EventSourceResponse(logs.follow(job.id, after))
