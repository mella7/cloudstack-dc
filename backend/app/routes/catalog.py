from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import clouds, pipeline, policy
from ..config import get_settings
from ..db import get_db
from ..deps import current_user
from ..models import Cloud, Project, User
from ..schema import Topology, ValidateRequest

router = APIRouter(tags=["catalog"])

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"


@lru_cache
def starter_templates() -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(TEMPLATE_DIR.glob("*.json"))]


def clean_errors(exc: ValidationError) -> list[str]:
    """Pydantic messages, without the 'Value error, ' prefix and with the
    field named when the problem is in one field."""
    out = []
    for err in exc.errors():
        msg = err["msg"].removeprefix("Value error, ")
        where = [str(p) for p in err["loc"] if p not in ("body", "topology")]
        field = where[-1] if where and not where[-1].isdigit() else ""
        out.append(f"{field}: {msg}" if field and err["type"] != "value_error" else msg)
    return out


@router.get("/catalog")
def catalog(user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = get_settings()
    connected = db.scalars(select(Cloud).order_by(Cloud.builtin.desc(), Cloud.name)).all()
    p = policy.load()
    default_ttl, max_ttl = policy.ttl_bounds(p)
    return {
        "dry_run": s.dry_run,
        "zone": s.zone,
        "clouds": [clouds.summary(c) for c in connected],
        "defaults": {"template": s.template, "service_offering": s.service_offering},
        "templates": starter_templates(),
        "presets": [
            {"id": "none", "label": "Nothing"},
            {"id": "nginx", "label": "nginx web server"},
            {"id": "docker", "label": "Docker engine"},
            {"id": "postgres", "label": "PostgreSQL"},
        ],
        "policy": {
            "limits": p.get("limits", {}),
            "quota": policy.quota_for(user.role, p),
            "ttl": {"default_hours": default_ttl, "max_hours": max_ttl},
            "allowed": p.get("allowed", {}),
            "exposure": p.get("exposure", {}),
        },
    }


@router.post("/validate")
def validate(body: ValidateRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Called while the user is drawing. Same schema and policy code as a
    real submission, so the canvas cannot disagree with the server."""
    elsewhere = pipeline.usage_elsewhere(db, user.username, body.project_id)
    quota = policy.quota_for(user.role)
    try:
        topo = Topology.model_validate(body.topology)
    except ValidationError as exc:
        return {"valid": False, "errors": clean_errors(exc), "findings": [], "usage": elsewhere, "quota": quota}
    ttl = None
    if body.project_id:
        project = db.get(Project, body.project_id)
        ttl = project.ttl_hours if project else None
    findings = policy.evaluate(
        topo, role=user.role, usage_elsewhere=elsewhere, has_ssh_key=bool(user.ssh_public_key), ttl_hours=ttl
    )
    counts = topo.counts()
    return {
        "valid": not policy.denied(findings),
        "errors": [],
        "findings": [f.as_dict() for f in findings],
        "usage": {k: elsewhere.get(k, 0) + counts.get(k, 0) for k in quota},
        "quota": quota,
    }
