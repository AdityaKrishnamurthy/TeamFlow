import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_app_settings, get_current_user
from app.auth.service import normalize_email
from app.core.config import Settings
from app.core.errors import ProblemDetailError
from app.db.redis import get_redis
from app.db.session import get_db
from app.models.enums import OutboxStatus
from app.models.outbox import OutboxEvent
from app.models.user import User
from app.schemas.outbox import OutboxEventResponse

router = APIRouter(prefix="/admin/outbox", tags=["admin"])


async def require_admin(
    current_user: Annotated[User, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> User:
    """Restrict admin endpoints to email addresses configured in ADMIN_EMAILS."""
    if normalize_email(current_user.email) not in settings.admin_email_set:
        raise ProblemDetailError(
            status_code=403,
            title="Forbidden",
            detail="Admin access is required.",
            error_type="https://teamflow.dev/problems/admin-required",
        )
    return current_user


@router.get("", response_model=list[OutboxEventResponse])
async def list_outbox_events(
    _: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: Annotated[OutboxStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[OutboxEventResponse]:
    """List outbox events filtered by status (e.g. dead) newest first."""
    stmt = select(OutboxEvent)
    if status_filter is not None:
        stmt = stmt.where(OutboxEvent.status == status_filter)
    rows = (
        (
            await db.execute(
                stmt.order_by(OutboxEvent.created_at.desc(), OutboxEvent.id.desc()).limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return [OutboxEventResponse.model_validate(row) for row in rows]


@router.post("/{event_id}/retry", response_model=OutboxEventResponse)
async def retry_outbox_event(
    event_id: uuid.UUID,
    _: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> OutboxEventResponse:
    """Reset a dead or failed outbox event back to pending for immediate delivery."""
    event = (
        await db.execute(select(OutboxEvent).where(OutboxEvent.id == event_id))
    ).scalar_one_or_none()
    if event is None:
        raise ProblemDetailError(
            status_code=404,
            title="Outbox event not found",
            detail="Outbox event not found.",
            error_type="https://teamflow.dev/problems/outbox-event-not-found",
        )

    event.status = OutboxStatus.PENDING
    event.attempts = 0
    event.next_attempt_at = datetime.now(UTC)
    event.last_error = None
    await db.commit()
    await db.refresh(event)
    await redis.delete(f"outbox:handled:{event.id}")
    return OutboxEventResponse.model_validate(event)
