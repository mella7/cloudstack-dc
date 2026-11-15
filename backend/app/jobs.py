"""The job queue and its state machine.

    queued -> planning -> awaiting_approval -> approved -> applying -> reconciling -> succeeded
                 |               |                            |             |
               failed        cancelled                      failed        failed

Jobs live in the database, not in process memory, so a restart loses
nothing: queued and approved jobs are picked up again, and jobs that were
mid-run when the process died are found by their stale heartbeat and marked
failed with their Terraform state intact.

Every transition goes through `move`, which is a compare-and-set in SQL.
Two workers racing for the same job cannot both win.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import ACTIVE_JOB_STATES, Job, Project, now

TRANSITIONS: dict[str, set[str]] = {
    "queued": {"planning", "cancelled"},
    "planning": {"awaiting_approval", "approved", "succeeded", "failed"},
    "awaiting_approval": {"approved", "cancelled"},
    "approved": {"applying"},
    "applying": {"reconciling", "failed"},
    "reconciling": {"succeeded", "failed"},
}
RUNNING = ("planning", "applying", "reconciling")
CLAIMABLE = {"queued": "planning", "approved": "applying"}


class Conflict(Exception):
    pass


class IllegalTransition(Exception):
    pass


def enqueue(db: Session, project: Project, kind: str, requested_by: str, auto_approve: bool = False) -> Job:
    """Raises Conflict if the project already has an unfinished job. The
    partial unique index on jobs is what actually enforces this."""
    job = Job(
        project_id=project.id,
        kind=kind,
        requested_by=requested_by,
        auto_approve=auto_approve,
        topology=project.topology,
    )
    db.add(job)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise Conflict("this project already has a run in progress") from exc
    return job


def move(db: Session, job_id: str, source: str, target: str, **fields) -> bool:
    """Compare-and-set. Returns False if the job was not in `source`."""
    if target not in TRANSITIONS.get(source, set()):
        raise IllegalTransition(f"{source} -> {target}")
    if target in ("succeeded", "failed", "cancelled"):
        fields.setdefault("finished_at", now())
    result = db.execute(update(Job).where(Job.id == job_id, Job.status == source).values(status=target, **fields))
    db.commit()
    return result.rowcount == 1


def claim(db: Session, worker_id: str) -> Job | None:
    """Take the oldest job that is waiting for a worker."""
    candidates = db.scalars(select(Job).where(Job.status.in_(CLAIMABLE)).order_by(Job.created_at).limit(5)).all()
    for job in candidates:
        stamp = now()
        fields = {"worker_id": worker_id, "heartbeat_at": stamp}
        if job.status == "queued":
            fields["started_at"] = stamp
        if move(db, job.id, job.status, CLAIMABLE[job.status], **fields):
            db.refresh(job)
            return job
    return None


def heartbeat(db: Session, job_id: str) -> None:
    db.execute(update(Job).where(Job.id == job_id).values(heartbeat_at=now()))
    db.commit()


def recover(db: Session, stale_after_seconds: int) -> int:
    """Fail jobs whose worker stopped heartbeating. Terraform state is kept
    on disk, so retrying picks up from what was actually created."""
    cutoff = now() - timedelta(seconds=stale_after_seconds)
    stale = db.scalars(
        select(Job).where(Job.status.in_(RUNNING), (Job.heartbeat_at.is_(None)) | (Job.heartbeat_at < cutoff))
    ).all()
    for job in stale:
        job.status = "failed"
        job.finished_at = now()
        job.error = "the worker stopped while this run was in progress; state was kept, so a retry is safe"
        project = db.get(Project, job.project_id)
        if project is not None:
            project.status = "failed"
    db.commit()
    return len(stale)


def active(db: Session, project_id: str) -> Job | None:
    return db.scalars(select(Job).where(Job.project_id == project_id, Job.status.in_(ACTIVE_JOB_STATES))).first()


def latest(db: Session, project_id: str) -> Job | None:
    return db.scalars(select(Job).where(Job.project_id == project_id).order_by(Job.created_at.desc()).limit(1)).first()
