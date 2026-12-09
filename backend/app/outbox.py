from datetime import UTC, datetime
from typing import Any

from sqlalchemy import event as sa_event
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import OutboxStatus
from app.models.outbox import OutboxEvent
from app.services.inprocess_relay import notify_outbox


def emit(
    session: AsyncSession,
    event_type: str,
    payload: dict[str, Any],
    *,
    available_at: datetime | None = None,
) -> OutboxEvent:
    """Insert an outbox event into the caller's active database transaction."""
    event = OutboxEvent(
        event_type=event_type,
        payload=payload,
        status=OutboxStatus.PENDING,
        attempts=0,
        next_attempt_at=available_at or datetime.now(UTC),
    )
    session.add(event)
    # Wake the in-process relay (if enabled) once this transaction commits.
    sync_session = session.sync_session
    if not sa_event.contains(sync_session, "after_commit", _after_commit):
        sa_event.listen(sync_session, "after_commit", _after_commit, once=True)
    return event


def _after_commit(_session: object) -> None:
    notify_outbox()
