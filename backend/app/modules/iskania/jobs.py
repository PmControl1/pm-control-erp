"""A small, bounded background runner for batch processing, inside the app process.

The office deployment runs the app, PostgreSQL and the reverse proxy, and no
queue worker. So processing runs as an asyncio task in the app, at most
``OE_ISKANIA_MAX_CONCURRENT_BATCHES`` at a time, and all of its state lives in
PostgreSQL. Nothing depends on a worker that is not deployed.

After a restart, :func:`resume_interrupted` schedules every batch that was
queued or whose worker stopped reporting, and the database claim in
``IskaniaRepository.claim_batch`` makes sure only one process takes each one,
even with several app workers.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any

logger = logging.getLogger(__name__)

_semaphore: asyncio.Semaphore | None = None
_tasks: dict[uuid.UUID, asyncio.Task[Any]] = {}
#: Seconds before a batch that failed transiently is tried again.
RETRY_DELAY_S = 30.0


def _limit() -> asyncio.Semaphore:
    global _semaphore
    if _semaphore is None:
        from app.config import get_settings

        _semaphore = asyncio.Semaphore(max(1, int(get_settings().iskania_max_concurrent_batches)))
    return _semaphore


async def _run(batch_id: uuid.UUID, delay: float) -> None:
    from app.modules.iskania.pipeline import process_batch

    try:
        if delay:
            await asyncio.sleep(delay)
        async with _limit():
            await process_batch(batch_id)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 - a background task must never die silently
        logger.exception("iskania: background processing of %s crashed", batch_id)
    finally:
        _tasks.pop(batch_id, None)


def schedule(batch_id: uuid.UUID, *, delay: float = 0.0) -> None:
    """Start processing a batch in the background, once per process."""
    task = _tasks.get(batch_id)
    if task is not None and not task.done():
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        logger.warning("iskania: no running loop to schedule %s; it will resume on next start", batch_id)
        return
    _tasks[batch_id] = loop.create_task(_run(batch_id, delay))


def schedule_later(batch_id: uuid.UUID) -> None:
    """Try a transiently failed batch again after a pause."""
    _tasks.pop(batch_id, None)
    schedule(batch_id, delay=RETRY_DELAY_S)


async def resume_interrupted() -> int:
    """Schedule batches a previous process left queued or abandoned. Returns how many."""
    from app.config import get_settings
    from app.database import async_session_factory
    from app.modules.iskania.repository import IskaniaRepository

    if not get_settings().iskania_enabled:
        return 0
    try:
        async with async_session_factory() as session:
            ids = await IskaniaRepository(session).resumable_batch_ids()
    except Exception:  # noqa: BLE001 - a missing table on first boot is not an error
        logger.debug("iskania: resume scan skipped", exc_info=True)
        return 0
    for batch_id in ids:
        schedule(batch_id, delay=2.0)
    if ids:
        logger.info("iskania: resuming %d interrupted batch(es)", len(ids))
    return len(ids)


def running() -> list[uuid.UUID]:
    return [bid for bid, task in _tasks.items() if not task.done()]


async def wait_idle(timeout: float = 30.0) -> None:
    """Wait for scheduled tasks to finish. For tests and orderly shutdown."""
    tasks = [t for t in _tasks.values() if not t.done()]
    if tasks:
        await asyncio.wait(tasks, timeout=timeout)
