"""Job logs live in the database, one row per line with a sequence number.

That makes the stream resumable: a browser that reloads or loses its
connection sends the last sequence number it saw and gets everything after
it, instead of joining a deploy halfway through.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from sqlalchemy import func, select

from . import db
from .models import Job, LogLine
from .security import mask

TERMINAL = {"succeeded", "failed", "cancelled"}
# States where nothing more will be written until a person acts.
PARKED = TERMINAL | {"awaiting_approval"}


def writer(job_id: str, secrets: tuple[str, ...] = ()):
    """Returns an async log function bound to one job. Every line is masked
    before it is stored, so secrets never reach the database or the stream."""

    with db.session() as s:
        seq = s.scalar(select(func.coalesce(func.max(LogLine.seq), 0)).where(LogLine.job_id == job_id)) or 0
    counter = {"seq": seq}

    async def log(text: str) -> None:
        counter["seq"] += 1
        with db.session() as s:
            s.add(LogLine(job_id=job_id, seq=counter["seq"], text=mask(text, secrets)))

    return log


def read(job_id: str, after: int = 0, limit: int = 2000) -> list[LogLine]:
    with db.session() as s:
        stmt = select(LogLine).where(LogLine.job_id == job_id, LogLine.seq > after).order_by(LogLine.seq).limit(limit)
        return list(s.scalars(stmt))


async def follow(job_id: str, after: int = 0, poll: float = 0.3) -> AsyncIterator[dict]:
    """Replay from `after`, then tail. Ends when the job is parked and every
    line has been sent."""
    last_status = None
    while True:
        lines = read(job_id, after)
        for line in lines:
            after = line.seq
            yield {"event": "log", "id": str(line.seq), "data": line.text}
        with db.session() as s:
            job = s.get(Job, job_id)
            status = job.status if job else "failed"
        if status != last_status:
            last_status = status
            yield {"event": "status", "data": status}
        if status in PARKED and not lines:
            yield {"event": "end", "data": status}
            return
        if not lines:
            await asyncio.sleep(poll)
