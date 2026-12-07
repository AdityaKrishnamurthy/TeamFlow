import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel


class ActivityLogResponse(BaseModel):
    """Activity log entry returned in a project's activity feed."""

    id: uuid.UUID
    project_id: uuid.UUID
    actor_id: uuid.UUID | None
    actor_name: str | None
    entity_type: str
    entity_id: uuid.UUID
    action: str
    metadata: dict[str, Any]
    created_at: datetime


class ActivityPageResponse(BaseModel):
    """Cursor-paginated project activity feed."""

    items: list[ActivityLogResponse]
    next_cursor: str | None = None
