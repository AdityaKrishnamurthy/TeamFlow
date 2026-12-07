import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ProblemDetailError
from app.core.pagination import decode_cursor, encode_cursor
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
    cursor: str | None = None,
    limit: int = 50,
) -> tuple[list[ActivityLogResponse], str | None]:
    """List project activity logs newest first with keyset cursor pagination."""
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

    if cursor is not None:
        data = decode_cursor(cursor)
        try:
            cursor_dt = datetime.fromisoformat(str(data["v"]))
            cursor_id = uuid.UUID(str(data["id"]))
        except (KeyError, ValueError) as exc:
            raise ProblemDetailError(
                status_code=400,
                title="Invalid cursor",
                detail="Pagination cursor is malformed.",
                error_type="https://teamflow.dev/problems/invalid-cursor",
            ) from exc
        stmt = stmt.where(tuple_(ActivityLog.created_at, ActivityLog.id) < (cursor_dt, cursor_id))

    stmt = stmt.order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc()).limit(limit + 1)
    rows = (await db.execute(stmt)).all()
    has_more = len(rows) > limit
    page_rows = rows[:limit]
    items = [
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
        for entry, actor_name in page_rows
    ]
    next_cursor = None
    if has_more and page_rows:
        last_entry = page_rows[-1][0]
        next_cursor = encode_cursor(
            {"v": last_entry.created_at.isoformat(), "id": str(last_entry.id)}
        )
    return items, next_cursor
