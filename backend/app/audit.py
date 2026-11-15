"""Append-only record of who did what. Written in the same transaction as
the change it describes, so the log cannot disagree with the data."""

from __future__ import annotations

from sqlalchemy.orm import Session

from .models import AuditEvent


def record(db: Session, actor: str, action: str, project_id: str | None = None, **detail) -> None:
    db.add(AuditEvent(actor=actor, action=action, project_id=project_id, detail=detail))
