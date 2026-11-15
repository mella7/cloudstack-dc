"""The queue's guarantees, tested at the database."""

from datetime import timedelta

import pytest

from app import db, jobs
from app.models import Job, Project, now
from conftest import topology


@pytest.fixture
def project():
    db.init_db()
    with db.session() as s:
        p = Project(owner="alice", name="demo", topology=topology())
        s.add(p)
        s.flush()
        return p.id


def enqueue(project_id, kind="deploy"):
    with db.session() as s:
        return jobs.enqueue(s, s.get(Project, project_id), kind, "alice").id


def status(job_id):
    with db.session() as s:
        return s.get(Job, job_id).status


def test_a_project_can_only_have_one_unfinished_job(project):
    enqueue(project)
    with pytest.raises(jobs.Conflict):
        enqueue(project)
    with pytest.raises(jobs.Conflict):
        enqueue(project, "destroy")


def test_a_finished_job_frees_the_project(project):
    first = enqueue(project)
    with db.session() as s:
        jobs.move(s, first, "queued", "cancelled")
    assert enqueue(project) != first


def test_only_one_worker_can_claim_a_job(project):
    job_id = enqueue(project)
    with db.session() as a, db.session() as b:
        assert jobs.move(a, job_id, "queued", "planning", worker_id="w1") is True
        assert jobs.move(b, job_id, "queued", "planning", worker_id="w2") is False
    with db.session() as s:
        assert s.get(Job, job_id).worker_id == "w1"
        assert jobs.claim(s, "w3") is None


def test_illegal_transitions_raise(project):
    job_id = enqueue(project)
    with db.session() as s:
        for target in ("applying", "succeeded", "reconciling"):
            with pytest.raises(jobs.IllegalTransition):
                jobs.move(s, job_id, "queued", target)
    assert status(job_id) == "queued"


def test_a_plan_cannot_be_applied_without_passing_through_approval():
    assert "applying" not in jobs.TRANSITIONS["planning"]
    assert "applying" not in jobs.TRANSITIONS["awaiting_approval"]
    assert jobs.TRANSITIONS["approved"] == {"applying"}


def test_claim_takes_the_oldest_and_stamps_it(project):
    job_id = enqueue(project)
    with db.session() as s:
        job = jobs.claim(s, "w1")
        assert (job.id, job.status, job.worker_id) == (job_id, "planning", "w1")
        assert job.started_at and job.heartbeat_at


def test_jobs_orphaned_by_a_dead_worker_are_failed_and_the_project_released(project):
    job_id = enqueue(project)
    with db.session() as s:
        jobs.claim(s, "dead-worker")
        s.get(Job, job_id).heartbeat_at = now() - timedelta(minutes=10)
    with db.session() as s:
        assert jobs.recover(s, stale_after_seconds=90) == 1
    with db.session() as s:
        job = s.get(Job, job_id)
        assert job.status == "failed" and "retry is safe" in job.error and job.finished_at
        assert s.get(Project, project).status == "failed"
    assert enqueue(project)


def test_a_live_job_and_a_waiting_job_survive_recovery(project):
    job_id = enqueue(project)
    with db.session() as s:
        assert jobs.recover(s, 90) == 0, "queued jobs are not running, a restart must not fail them"
        jobs.claim(s, "w1")
        jobs.heartbeat(s, job_id)
        assert jobs.recover(s, 90) == 0
    assert status(job_id) == "planning"
