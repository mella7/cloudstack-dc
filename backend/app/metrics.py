"""Prometheus metrics. One registry per process, scraped at /metrics."""

from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest
from sqlalchemy import func, select

from . import db
from .models import Job, Project

REGISTRY = CollectorRegistry()

JOBS = Counter("dc_jobs_total", "Finished jobs", ["kind", "result"], registry=REGISTRY)
STAGE_SECONDS = Histogram(
    "dc_job_stage_seconds",
    "Time spent in each pipeline stage",
    ["kind", "stage"],
    buckets=(1, 5, 15, 30, 60, 120, 300, 600, 1200),
    registry=REGISTRY,
)
POLICY_DENIALS = Counter("dc_policy_denials_total", "Submissions blocked by policy", ["rule"], registry=REGISTRY)
LOGINS = Counter("dc_logins_total", "Login attempts", ["result"], registry=REGISTRY)
REAPED = Counter("dc_projects_reaped_total", "Projects destroyed because their lifetime ran out", registry=REGISTRY)
PROJECTS = Gauge("dc_projects", "Projects by status", ["status"], registry=REGISTRY)
JOBS_OPEN = Gauge("dc_jobs_open", "Unfinished jobs by status", ["status"], registry=REGISTRY)


def render() -> bytes:
    """Gauges are read from the database at scrape time, so they are right
    even when several API processes share one database."""
    PROJECTS.clear()
    JOBS_OPEN.clear()
    with db.session() as s:
        for status, n in s.execute(select(Project.status, func.count()).group_by(Project.status)):
            PROJECTS.labels(status).set(n)
        open_jobs = select(Job.status, func.count()).where(Job.finished_at.is_(None)).group_by(Job.status)
        for status, n in s.execute(open_jobs):
            JOBS_OPEN.labels(status).set(n)
    return generate_latest(REGISTRY)
