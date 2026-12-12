"""The worker: claims jobs, runs their stages, expires old projects.

Runs inside the API process by default (one less thing to deploy for a small install),
or on its own with `python -m app.worker` when the API should stay
responsive under load. Either way all coordination goes through the
database, so several workers can run side by side.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid

from sqlalchemy import select

from . import audit, db, jobs, metrics, pipeline
from .config import get_settings
from .models import Project, now

log = logging.getLogger("cloudstack_dc.worker")

STAGES = {"planning": pipeline.plan_stage, "applying": pipeline.apply_stage}


class Worker:
    def __init__(self) -> None:
        self.id = f"worker-{uuid.uuid4().hex[:8]}"
        self.tasks: set[asyncio.Task] = set()
        self._stop = asyncio.Event()

    # ---- one job -------------------------------------------------------

    async def _run(self, job_id: str, status: str) -> None:
        beat = asyncio.create_task(self._heartbeat(job_id))
        try:
            await STAGES[status](job_id)
        except Exception as exc:  # a bug in a stage must not kill the loop
            log.exception("job %s crashed", job_id)
            with db.session() as s:
                job = s.get(jobs.Job, job_id)
                if job and job.status in jobs.RUNNING:
                    project = s.get(Project, job.project_id)
                    project.status = "failed"
                    jobs.move(s, job_id, job.status, "failed", error=f"internal error: {exc.__class__.__name__}")
        finally:
            beat.cancel()

    async def _heartbeat(self, job_id: str) -> None:
        while True:
            await asyncio.sleep(10)
            with db.session() as s:
                jobs.heartbeat(s, job_id)

    def _claim(self) -> tuple[str, str] | None:
        with db.session() as s:
            job = jobs.claim(s, self.id)
            return (job.id, job.status) if job else None

    # ---- loops ---------------------------------------------------------

    async def run_forever(self) -> None:
        s = get_settings()
        log.info("%s started, concurrency %d", self.id, s.worker_concurrency)
        last_sweep = 0.0
        while not self._stop.is_set():
            if time.monotonic() - last_sweep > min(s.reaper_interval_seconds, 15):
                last_sweep = time.monotonic()
                with db.session() as session:
                    jobs.recover(session, s.job_stale_seconds)
                reap_expired()
            while len(self.tasks) < s.worker_concurrency:
                claimed = self._claim()
                if not claimed:
                    break
                task = asyncio.create_task(self._run(*claimed))
                self.tasks.add(task)
                task.add_done_callback(self.tasks.discard)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=s.worker_poll_seconds)
            except TimeoutError:
                pass
        if self.tasks:
            await asyncio.gather(*self.tasks, return_exceptions=True)

    def stop(self) -> None:
        self._stop.set()

    async def drain(self, limit: int = 100) -> int:
        """Run every claimable job to its next resting point, in order.
        Used by tests and by one-shot scripts."""
        done = 0
        while done < limit:
            claimed = self._claim()
            if not claimed:
                return done
            await self._run(*claimed)
            done += 1
        return done


def reap_expired() -> int:
    """Queue a destroy for every project whose lifetime has run out."""
    reaped = 0
    with db.session() as s:
        expired = s.scalars(
            select(Project).where(
                Project.expires_at.is_not(None),
                Project.expires_at < now(),
                Project.status.in_(("running", "failed")),
            )
        ).all()
        for project in expired:
            if jobs.active(s, project.id):
                continue
            try:
                jobs.enqueue(s, project, "destroy", "system:reaper", auto_approve=True)
            except jobs.Conflict:
                continue
            project.status = "destroying"
            audit.record(s, "system:reaper", "project.expired", project.id, name=project.name, owner=project.owner)
            metrics.REAPED.inc()
            reaped += 1
    return reaped


async def _main() -> None:
    logging.basicConfig(level=logging.INFO)
    get_settings().assert_safe()
    db.init_db()
    await Worker().run_forever()


if __name__ == "__main__":
    asyncio.run(_main())
