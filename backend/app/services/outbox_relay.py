import random
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Protocol

from redis.asyncio import Redis
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.enums import OutboxStatus
from app.models.outbox import OutboxEvent

MAX_OUTBOX_ATTEMPTS = 8
MAX_BACKOFF_SECONDS = 300
STALE_PROCESSING_TIMEOUT = timedelta(minutes=2)


class OutboxHandler(Protocol):
    """Callable interface for handling a single claimed outbox event."""

    def __call__(self, event: OutboxEvent, *, redis: Redis) -> Awaitable[None]: ...


def utc_now() -> datetime:
    """Default wall-clock source for outbox scheduling."""
    return datetime.now(UTC)


def default_jitter(attempts: int) -> float:
    """Compute bounded positive jitter (seconds) for retry backoff."""
    base = min(2**attempts, MAX_BACKOFF_SECONDS)
    return random.uniform(0.0, min(15.0, base * 0.25))


def compute_next_attempt(
    now: datetime,
    attempts: int,
    *,
    jitter_fn: Callable[[int], float] = default_jitter,
) -> datetime:
    """Compute next retry timestamp: now + min(2^attempts, 300)s + jitter."""
    backoff = min(2**attempts, MAX_BACKOFF_SECONDS)
    jitter = max(0.0, float(jitter_fn(attempts)))
    return now + timedelta(seconds=backoff + jitter)


async def claim_due_events(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    batch_size: int = 100,
    now_fn: Callable[[], datetime] = utc_now,
) -> list[OutboxEvent]:
    """Claim up to batch_size due pending (or stale processing) outbox events."""
    now = now_fn()
    stale_cutoff = now - STALE_PROCESSING_TIMEOUT
    async with session_factory() as db:
        rows = list(
            (
                await db.execute(
                    select(OutboxEvent)
                    .where(
                        or_(
                            (OutboxEvent.status == OutboxStatus.PENDING)
                            & (OutboxEvent.next_attempt_at <= now),
                            (OutboxEvent.status == OutboxStatus.PROCESSING)
                            & (OutboxEvent.updated_at <= stale_cutoff),
                        )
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
    jitter_fn: Callable[[int], float] = default_jitter,
) -> int:
    """Claim a batch of due outbox events, dispatch idempotently, and handle retries/DLQ."""
    events = await claim_due_events(session_factory, batch_size=batch_size, now_fn=now_fn)
    if not events:
        return 0

    for event in events:
        handled_key = f"outbox:handled:{event.id}"
        try:
            already_handled = bool(await redis.exists(handled_key))
            if not already_handled:
                handler = handlers.get(event.event_type)
                if handler is not None:
                    await handler(event, redis=redis)
                await redis.set(handled_key, "1", ex=86400)
        except Exception as exc:
            now = now_fn()
            next_attempts = event.attempts + 1
            error_text = f"{type(exc).__name__}: {exc}"[:2000]
            if next_attempts >= MAX_OUTBOX_ATTEMPTS:
                values: dict[str, object] = {
                    "status": OutboxStatus.DEAD,
                    "attempts": next_attempts,
                    "last_error": error_text,
                    "updated_at": now,
                }
            else:
                values = {
                    "status": OutboxStatus.PENDING,
                    "attempts": next_attempts,
                    "next_attempt_at": compute_next_attempt(
                        now, next_attempts, jitter_fn=jitter_fn
                    ),
                    "last_error": error_text,
                    "updated_at": now,
                }
            async with session_factory() as db:
                await db.execute(
                    update(OutboxEvent).where(OutboxEvent.id == event.id).values(**values)
                )
                await db.commit()
            continue

        now = now_fn()
        async with session_factory() as db:
            await db.execute(
                update(OutboxEvent)
                .where(OutboxEvent.id == event.id)
                .values(status=OutboxStatus.DONE, last_error=None, updated_at=now)
            )
            await db.commit()

    return len(events)
