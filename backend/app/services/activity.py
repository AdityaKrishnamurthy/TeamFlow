import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity import ActivityLog
from app.models.user import User
from app.schemas.activity import ActivityLogResponse


def serialize_diff_value(value: Any) -> Any:
    """Convert domain values into JSON-serializable primitives for activity diffs."""
    if value is None:
        return None
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


async def list_project_activity(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    task_id: uuid.UUID | None = None,
) -> list[ActivityLogResponse]:
    """List project activity logs newest first, optionally filtered to one task."""
    stmt = (
        select(ActivityLog, User.name)
        .outerjoin(User, User.id == ActivityLog.actor_id)
        .where(ActivityLog.project_id == project_id)
    )
    if task_id is not None:
        stmt = stmt.where(
            (ActivityLog.entity_id == task_id)
            | (ActivityLog.meta["task_id"].astext == str(task_id))
        )
    stmt = stmt.order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc())
    rows = (await db.execute(stmt)).all()
    return [
        ActivityLogResponse(
            id=entry.id,
            project_id=entry.project_id,
            actor_id=entry.actor_id,
            actor_name=actor_name,
            entity_type=entry.entity_type,
            entity_id=entry.entity_id,
            action=entry.action,
            metadata=entry.meta,
            created_at=entry.created_at,
        )
        for entry, actor_name in rows
    ]
