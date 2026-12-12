from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, clouds, cloudstack, identity
from ..cloudstack import CloudStackError
from ..db import get_db
from ..deps import current_user, project_for
from ..models import Project, User

router = APIRouter(prefix="/projects/{project_id}/vms", tags=["machines"])

ACTIONS = ("start", "stop", "reboot")


def _client(db: Session, project: Project) -> tuple[cloudstack.CloudStack, User]:
    """Machine operations run as the project's owner, whoever clicked. The
    audit log records who that was."""
    owner = db.scalars(select(User).where(User.username == project.owner)).one()
    cloud = clouds.for_project(db, project)
    return cloudstack.build(identity.credentials_for(db, owner, cloud), clouds.settings_for(cloud)), owner


def _machine_id(project: Project, name: str) -> str:
    machine = (project.outputs or {}).get("machines", {}).get(name)
    if machine is None:
        raise HTTPException(404, f"no running machine called {name} in this project")
    return machine["id"]


@router.get("")
def list_vms(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    project = project_for(db, project_id, user)
    machines = (project.outputs or {}).get("machines", {})
    if not machines:
        return []
    cs, _ = _client(db, project)
    out = []
    for name, machine in machines.items():
        try:
            state = cs.vm_state(machine["id"])
        except CloudStackError:
            state = "Unknown"
        out.append({"name": name, "id": machine["id"], "ip": machine.get("ip", ""), "state": state})
    return out


@router.post("/{name}/{action}")
def vm_action(
    project_id: str, name: str, action: str, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    if action not in ACTIONS:
        raise HTTPException(400, f"unknown action {action}")
    project = project_for(db, project_id, user)
    vm_id = _machine_id(project, name)
    cs, _ = _client(db, project)
    try:
        state = cs.vm_action(vm_id, action)
    except CloudStackError as exc:
        raise HTTPException(502, str(exc)) from exc
    audit.record(db, user.username, f"machine.{action}", project.id, machine=name)
    db.commit()
    return {"name": name, "state": state}


@router.get("/{name}/console")
def vm_console(project_id: str, name: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    project = project_for(db, project_id, user)
    vm_id = _machine_id(project, name)
    cs, owner = _client(db, project)
    try:
        account, password = identity.console_login(db, owner, clouds.for_project(db, project))
        url = cs.console_url(vm_id, account, password)
    except CloudStackError as exc:
        raise HTTPException(502, str(exc)) from exc
    audit.record(db, user.username, "machine.console", project.id, machine=name)
    db.commit()
    return {"url": url}
