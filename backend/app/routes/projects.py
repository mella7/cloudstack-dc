from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, clouds, generator, jobs, metrics, pipeline, policy
from ..db import get_db
from ..deps import current_user, project_for
from ..models import Job, Project, User, iso, now
from ..schema import ExtendRequest, ProjectWrite, Topology

router = APIRouter(prefix="/projects", tags=["projects"])


def present(db: Session, project: Project) -> dict:
    job = jobs.active(db, project.id) or jobs.latest(db, project.id)
    return {
        "id": project.id,
        "owner": project.owner,
        "name": project.name,
        "cloud": clouds.summary(clouds.for_project(db, project)),
        "status": project.status,
        "topology": project.topology,
        "applied_topology": project.applied_topology,
        "layout": project.layout or {},
        "outputs": project.outputs or {},
        "ttl_hours": project.ttl_hours,
        "expires_at": iso(project.expires_at),
        "created_at": iso(project.created_at),
        "updated_at": iso(project.updated_at),
        "job": job.as_dict() if job else None,
    }


def _check_policy(db: Session, user: User, body: ProjectWrite, project_id: str | None, ttl: int) -> None:
    findings = policy.evaluate(
        body.topology,
        role=user.role,
        usage_elsewhere=pipeline.usage_elsewhere(db, user.username, project_id),
        has_ssh_key=bool(user.ssh_public_key),
        ttl_hours=ttl,
    )
    blocked = policy.denied(findings)
    if blocked:
        for f in blocked:
            metrics.POLICY_DENIALS.labels(f.rule).inc()
        audit.record(db, user.username, "policy.denied", project_id, rules=[f.rule for f in blocked])
        db.commit()
        raise HTTPException(
            422,
            {"message": "; ".join(f.message for f in blocked), "findings": [f.as_dict() for f in findings]},
        )


def _enqueue(db: Session, project: Project, kind: str, user: User, auto_approve: bool = False) -> Job:
    try:
        return jobs.enqueue(db, project, kind, user.username, auto_approve)
    except jobs.Conflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("")
def list_projects(scope: str = "mine", user: User = Depends(current_user), db: Session = Depends(get_db)):
    stmt = select(Project).order_by(Project.created_at.desc())
    if not (scope == "all" and user.role == "admin"):
        stmt = stmt.where(Project.owner == user.username)
    return [present(db, p) for p in db.scalars(stmt)]


@router.post("", status_code=201)
def create_project(body: ProjectWrite, user: User = Depends(current_user), db: Session = Depends(get_db)):
    taken = db.scalars(
        select(Project).where(Project.owner == user.username, Project.name == body.name, Project.status != "destroyed")
    ).first()
    if taken:
        raise HTTPException(409, f"you already have a project called {body.name}")
    cloud = clouds.get(db, body.cloud_id)
    if cloud is None:
        raise HTTPException(422, "that cloud is not connected")
    provider = clouds.PROVIDERS[cloud.provider]
    if not provider.deploys:
        raise HTTPException(422, f"{cloud.name} is a {provider.label} cloud. {clouds.next_release(provider)}")
    default_ttl, _ = policy.ttl_bounds()
    ttl = body.ttl_hours or default_ttl
    _check_policy(db, user, body, None, ttl)

    project = Project(
        owner=user.username,
        name=body.name,
        cloud_id=cloud.id,
        topology=body.topology.model_dump(mode="json"),
        layout={k: v.model_dump() for k, v in body.layout.items()},
        ttl_hours=ttl,
        status="planning",
    )
    db.add(project)
    db.flush()
    job = _enqueue(db, project, "deploy", user)
    audit.record(
        db,
        user.username,
        "project.created",
        project.id,
        name=project.name,
        cloud=cloud.name,
        job=job.id,
        **body.topology.counts(),
    )
    db.commit()
    return present(db, project)


@router.get("/{project_id}")
def get_project(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return present(db, project_for(db, project_id, user))


@router.put("/{project_id}")
def update_project(
    project_id: str, body: ProjectWrite, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    project = project_for(db, project_id, user)
    if project.status == "destroyed":
        raise HTTPException(409, "this project was destroyed")
    if body.cloud_id and body.cloud_id != clouds.for_project(db, project).id:
        raise HTTPException(409, "a project stays on the cloud it was created on")
    owner = db.scalars(select(User).where(User.username == project.owner)).one()
    _check_policy(db, owner, body, project.id, body.ttl_hours or project.ttl_hours)
    if jobs.active(db, project.id):
        raise HTTPException(409, "this project already has a run in progress")

    project.topology = body.topology.model_dump(mode="json")
    project.layout = {k: v.model_dump() for k, v in body.layout.items()}
    if body.ttl_hours:
        project.ttl_hours = body.ttl_hours
    project.status = "planning"
    job = _enqueue(db, project, "deploy", user)
    audit.record(db, user.username, "project.edited", project.id, job=job.id, **body.topology.counts())
    db.commit()
    return present(db, project)


@router.post("/{project_id}/retry")
def retry_project(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    project = project_for(db, project_id, user)
    if project.status == "destroyed":
        raise HTTPException(409, "this project was destroyed")
    job = _enqueue(db, project, "deploy", user)
    project.status = "planning"
    audit.record(db, user.username, "project.retried", project.id, job=job.id)
    db.commit()
    return present(db, project)


@router.delete("/{project_id}")
def destroy_project(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The confirmation happens in the UI, where the user types the project
    name, so the destroy plan is applied without a second approval."""
    project = project_for(db, project_id, user)
    if project.status == "destroyed":
        raise HTTPException(409, "already destroyed")
    job = _enqueue(db, project, "destroy", user, auto_approve=True)
    project.status = "destroying"
    audit.record(db, user.username, "project.destroy_requested", project.id, job=job.id)
    db.commit()
    return present(db, project)


@router.post("/{project_id}/extend")
def extend_project(
    project_id: str, body: ExtendRequest, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    project = project_for(db, project_id, user)
    if project.expires_at is None:
        raise HTTPException(409, "this project has no running resources to extend")
    _, max_hours = policy.ttl_bounds()
    ceiling = now() + timedelta(hours=max_hours)
    project.expires_at = min(project.expires_at + timedelta(hours=body.hours), ceiling)
    audit.record(
        db, user.username, "project.extended", project.id, hours=body.hours, expires_at=iso(project.expires_at)
    )
    db.commit()
    return present(db, project)


@router.get("/{project_id}/terraform")
def get_terraform(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The HCL a canvas produces is part of what the portal teaches, so it
    is a first-class view. Rendered from the topology on request: there is
    no secret in it to leak, by construction."""
    project = project_for(db, project_id, user)
    owner = db.scalars(select(User).where(User.username == project.owner)).one()
    topo = Topology.model_validate(project.topology)
    cloud_settings = clouds.settings_for(clouds.for_project(db, project))
    return {"main.tf": generator.render(topo, pipeline.render_context(project, owner, cloud_settings))}


@router.get("/{project_id}/jobs")
def list_jobs(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    project = project_for(db, project_id, user)
    rows = db.scalars(select(Job).where(Job.project_id == project.id).order_by(Job.created_at.desc()).limit(25))
    return [j.as_dict() for j in rows]
