from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import OutboxStatus
from app.models.outbox import OutboxEvent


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
    return event
