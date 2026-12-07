from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Protocol

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.enums import OutboxStatus
from app.models.outbox import OutboxEvent


class OutboxHandler(Protocol):
    """Callable interface for handling a single claimed outbox event."""

    def __call__(self, event: OutboxEvent, *, redis: Redis) -> Awaitable[None]: ...


def utc_now() -> datetime:
    """Default wall-clock source for outbox scheduling."""
    return datetime.now(UTC)


async def claim_due_events(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    batch_size: int = 100,
    now_fn: Callable[[], datetime] = utc_now,
) -> list[OutboxEvent]:
    """Claim up to batch_size due pending outbox events using SKIP LOCKED."""
    now = now_fn()
    async with session_factory() as db:
        rows = list(
            (
                await db.execute(
                    select(OutboxEvent)
                    .where(
                        OutboxEvent.status == OutboxStatus.PENDING,
                        OutboxEvent.next_attempt_at <= now,
                    )
                    .order_by(
                        OutboxEvent.next_attempt_at.asc(),
                        OutboxEvent.created_at.asc(),
                        OutboxEvent.id.asc(),
                    )
                    .limit(batch_size)
                    .with_for_update(skip_locked=True)
                )
            )
            .scalars()
            .all()
        )
        if not rows:
            return []

        claimed_ids = [row.id for row in rows]
        await db.execute(
            update(OutboxEvent)
            .where(OutboxEvent.id.in_(claimed_ids))
            .values(status=OutboxStatus.PROCESSING, updated_at=now)
        )
        await db.commit()
        for row in rows:
            row.status = OutboxStatus.PROCESSING
        return rows


async def relay_once(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    handlers: dict[str, OutboxHandler],
    redis: Redis,
    batch_size: int = 100,
    now_fn: Callable[[], datetime] = utc_now,
) -> int:
    """Claim a batch of due outbox events and dispatch them idempotently."""
    events = await claim_due_events(session_factory, batch_size=batch_size, now_fn=now_fn)
    if not events:
        return 0

    for event in events:
        handled_key = f"outbox:handled:{event.id}"
        already_handled = bool(await redis.exists(handled_key))
        if not already_handled:
            handler = handlers.get(event.event_type)
            if handler is not None:
                await handler(event, redis=redis)
            await redis.set(handled_key, "1", ex=86400)

        now = now_fn()
        async with session_factory() as db:
            await db.execute(
                update(OutboxEvent)
                .where(OutboxEvent.id == event.id)
                .values(status=OutboxStatus.DONE, last_error=None, updated_at=now)
            )
            await db.commit()

    return len(events)
