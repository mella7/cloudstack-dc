from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base

# A job in any of these states owns its project. The partial unique index
# below makes "one active job per project" a database guarantee instead of a
# check-then-insert race between two browser tabs.
ACTIVE_JOB_STATES = ("queued", "planning", "awaiting_approval", "approved", "applying", "reconciling")
_ACTIVE_SQL = "status IN ('queued','planning','awaiting_approval','approved','applying','reconciling')"


def now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def new_id() -> str:
    return str(uuid.uuid4())


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    username: Mapped[str] = mapped_column(String, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String)
    role: Mapped[str] = mapped_column(String, default="member")  # member | admin
    ssh_public_key: Mapped[str] = mapped_column(Text, default="")

    # CloudStack identity for this user. The secret and password are stored
    # encrypted with a key derived from SECRET_KEY.
    cs_account: Mapped[str] = mapped_column(String, default="")
    cs_api_key: Mapped[str] = mapped_column(String, default="")
    cs_secret_enc: Mapped[str] = mapped_column(Text, default="")
    cs_password_enc: Mapped[str] = mapped_column(Text, default="")

    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)

    def public(self) -> dict:
        return {
            "username": self.username,
            "role": self.role,
            "has_ssh_key": bool(self.ssh_public_key),
            "ssh_public_key": self.ssh_public_key,
            "cloudstack_account": self.cs_account or None,
        }


class Cloud(Base):
    """A cloud the portal can put projects on.

    The primary cloud comes from the server's environment (CLOUDSTACK_*) and
    is mirrored here at startup so every project can point at a row. Clouds
    an admin connects in the UI keep their keys here, sealed with a key
    derived from SECRET_KEY. Non-secret fields are plain JSON, so the UI can
    show them back.
    """

    __tablename__ = "clouds"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String, unique=True)
    provider: Mapped[str] = mapped_column(String)  # cloudstack | openstack | proxmox | aws
    endpoint: Mapped[str] = mapped_column(String, default="")
    region: Mapped[str] = mapped_column(String, default="")  # zone, region or node
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    secrets_enc: Mapped[str] = mapped_column(Text, default="")
    builtin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str] = mapped_column(String, default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    # Last connection check: True, False, or None for never checked or not
    # checkable yet.
    check_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    check_message: Mapped[str] = mapped_column(Text, default="")
    checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class CloudAccount(Base):
    """A portal user's own account on a connected cloud. The primary cloud
    keeps using the columns on User, so existing installs need no move."""

    __tablename__ = "cloud_accounts"
    __table_args__ = (Index("uq_cloud_account", "cloud_id", "username", unique=True),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    cloud_id: Mapped[str] = mapped_column(String, ForeignKey("clouds.id"))
    username: Mapped[str] = mapped_column(String)
    account: Mapped[str] = mapped_column(String, default="")
    api_key: Mapped[str] = mapped_column(String, default="")
    secret_enc: Mapped[str] = mapped_column(Text, default="")
    password_enc: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    owner: Mapped[str] = mapped_column(String, index=True)
    name: Mapped[str] = mapped_column(String)
    # Which cloud the project lives on. Fixed at creation: moving would leave
    # the old resources behind. Null on rows from before 2.1, meaning the
    # primary cloud.
    cloud_id: Mapped[str | None] = mapped_column(String, nullable=True)

    # draft | planning | awaiting_approval | applying | running | failed |
    # destroying | destroyed
    status: Mapped[str] = mapped_column(String, default="draft")

    # topology is what the user last asked for. applied_topology is what the
    # cluster actually has, and only moves when an apply succeeds.
    topology: Mapped[dict] = mapped_column(JSON, default=dict)
    applied_topology: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Canvas positions. Presentation only, deliberately not part of topology.
    layout: Mapped[dict] = mapped_column(JSON, default=dict)

    outputs: Mapped[dict] = mapped_column(JSON, default=dict)
    # CloudStack ids of things Terraform does not own (static NAT addresses),
    # so destroy can clean them up.
    resource_ids: Mapped[dict] = mapped_column(JSON, default=dict)

    ttl_hours: Mapped[int] = mapped_column(Integer, default=72)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        Index(
            "uq_one_active_job_per_project",
            "project_id",
            unique=True,
            sqlite_where=text(_ACTIVE_SQL),
            postgresql_where=text(_ACTIVE_SQL),
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String, ForeignKey("projects.id"), index=True)
    kind: Mapped[str] = mapped_column(String)  # deploy | destroy
    status: Mapped[str] = mapped_column(String, default="queued", index=True)
    requested_by: Mapped[str] = mapped_column(String)
    auto_approve: Mapped[bool] = mapped_column(Boolean, default=False)

    # Snapshot of the topology this job is applying, so an edit made while a
    # plan is waiting for approval cannot change what gets applied.
    topology: Mapped[dict] = mapped_column(JSON, default=dict)
    plan_summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    plan_sha256: Mapped[str] = mapped_column(String, default="")
    error: Mapped[str] = mapped_column(Text, default="")

    worker_id: Mapped[str] = mapped_column(String, default="")
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "project_id": self.project_id,
            "kind": self.kind,
            "status": self.status,
            "requested_by": self.requested_by,
            "auto_approve": self.auto_approve,
            "plan": self.plan_summary,
            "plan_sha256": self.plan_sha256,
            "error": self.error,
            "created_at": iso(self.created_at),
            "started_at": iso(self.started_at),
            "finished_at": iso(self.finished_at),
        }


class LogLine(Base):
    __tablename__ = "log_lines"
    __table_args__ = (Index("ix_log_job_seq", "job_id", "seq", unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(String, ForeignKey("jobs.id"))
    seq: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(DateTime, default=now)


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    actor: Mapped[str] = mapped_column(String, index=True)
    action: Mapped[str] = mapped_column(String)
    project_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "at": iso(self.at),
            "actor": self.actor,
            "action": self.action,
            "project_id": self.project_id,
            "detail": self.detail,
        }


def iso(value: datetime | None) -> str | None:
    return value.isoformat() + "Z" if value else None
