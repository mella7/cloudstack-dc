"""Connecting clouds. Admins only: a connection holds an admin key."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import audit, clouds
from ..db import get_db
from ..deps import admin_only
from ..models import Cloud, CloudAccount, Project, User

router = APIRouter(prefix="/clouds", tags=["clouds"])


class CloudWrite(BaseModel):
    name: str = Field(min_length=1, max_length=48)
    provider: str
    values: dict[str, str] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("give the cloud a name")
        return v


class CloudTest(BaseModel):
    provider: str
    values: dict[str, str] = Field(default_factory=dict)


def _parse(provider: str, values: dict[str, str]) -> clouds.Connection:
    try:
        return clouds.parse(provider, values)
    except clouds.CloudInputError as exc:
        raise HTTPException(422, str(exc)) from exc


def _live_projects(db: Session) -> dict[str, int]:
    rows = db.execute(
        select(Project.cloud_id, func.count()).where(Project.status != "destroyed").group_by(Project.cloud_id)
    ).all()
    counts = {cloud_id or clouds.BUILTIN_ID: n for cloud_id, n in rows}
    return counts


def _owned(db: Session, cloud_id: str) -> Cloud:
    cloud = db.get(Cloud, cloud_id)
    if cloud is None:
        raise HTTPException(404, "no such cloud")
    return cloud


@router.get("/providers")
def providers(_: User = Depends(admin_only)):
    return [p.public() for p in clouds.PROVIDERS.values()]


@router.get("")
def list_clouds(_: User = Depends(admin_only), db: Session = Depends(get_db)):
    counts = _live_projects(db)
    rows = db.scalars(select(Cloud).order_by(Cloud.builtin.desc(), Cloud.name))
    return [clouds.public(c, counts.get(c.id, 0)) for c in rows]


@router.post("/test")
def test_connection(body: CloudTest, _: User = Depends(admin_only)):
    """Check a connection before saving it. Nothing is stored."""
    return clouds.check(_parse(body.provider, body.values)).as_dict()


@router.post("", status_code=201)
def connect(body: CloudWrite, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    conn = _parse(body.provider, body.values)
    if db.scalars(select(Cloud).where(Cloud.name == body.name)).first():
        raise HTTPException(409, f"a cloud called {body.name} is already connected")
    result = clouds.check(conn, saving=True)
    cloud = Cloud(
        name=body.name,
        provider=conn.provider,
        endpoint=conn.endpoint,
        region=conn.region,
        settings=conn.settings,
        secrets_enc=clouds.seal_secrets(conn.secrets),
        created_by=user.username,
    )
    clouds.record_check(cloud, result)
    db.add(cloud)
    db.flush()
    audit.record(db, user.username, "cloud.connected", cloud=cloud.name, provider=cloud.provider, state=result.state)
    db.commit()
    return clouds.public(cloud)


@router.post("/{cloud_id}/test")
def retest(cloud_id: str, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    cloud = _owned(db, cloud_id)
    result = clouds.check(clouds.connection_of(cloud), saving=True)
    clouds.record_check(cloud, result)
    audit.record(db, user.username, "cloud.checked", cloud=cloud.name, state=result.state)
    db.commit()
    return clouds.public(cloud, _live_projects(db).get(cloud.id, 0))


@router.delete("/{cloud_id}")
def disconnect(cloud_id: str, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    cloud = _owned(db, cloud_id)
    if cloud.builtin:
        raise HTTPException(409, "the primary cloud comes from the server configuration and cannot be removed here")
    live = _live_projects(db).get(cloud.id, 0)
    if live:
        raise HTTPException(
            409, f"{live} project{'s' if live != 1 else ''} still run on {cloud.name}; destroy them first"
        )
    # The portal's copies of each user's keys for that cloud go with it. The
    # accounts themselves stay on the cloud, for its operators to keep or
    # clean up.
    accounts = db.scalars(select(CloudAccount).where(CloudAccount.cloud_id == cloud.id)).all()
    for account in accounts:
        db.delete(account)
    db.flush()
    audit.record(db, user.username, "cloud.removed", cloud=cloud.name, provider=cloud.provider, accounts=len(accounts))
    db.delete(cloud)
    db.commit()
    return {"removed": cloud.name}
