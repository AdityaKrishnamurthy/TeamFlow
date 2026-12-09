"""Run the outbox relay inside the API process.

For free hosting (Render's free plan has no background workers) and to keep
Neon/Upstash quotas low: instead of polling every second, the relay wakes as
soon as a transaction that emitted outbox events commits, and otherwise runs
a slow sweep that picks up retries and anything missed. When the API is idle
it makes no database or Redis calls between sweeps.
"""

import asyncio
import contextlib
import logging

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services.outbox_relay import OutboxHandler, relay_once

logger = logging.getLogger(__name__)

_wakeup: asyncio.Event | None = None


def notify_outbox() -> None:
    """Wake the in-process relay, if one is running in this event loop."""
    if _wakeup is not None:
        _wakeup.set()


class InProcessOutboxRelay:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        handlers: dict[str, OutboxHandler],
        redis: Redis,
        sweep_seconds: float = 30.0,
    ) -> None:
        self._session_factory = session_factory
        self._handlers = handlers
        self._redis = redis
        self._sweep_seconds = sweep_seconds
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        global _wakeup
        _wakeup = asyncio.Event()
        _wakeup.set()  # drain anything left from before a restart
        self._task = asyncio.create_task(self._run(_wakeup), name="outbox-relay")

    async def stop(self) -> None:
        global _wakeup
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        self._task = None
        _wakeup = None

    async def _run(self, wakeup: asyncio.Event) -> None:
        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(wakeup.wait(), timeout=self._sweep_seconds)
            wakeup.clear()
            try:
                while await self._relay_batch() > 0:
                    pass
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("outbox relay pass failed")

    async def _relay_batch(self) -> int:
        return await relay_once(self._session_factory, handlers=self._handlers, redis=self._redis)
