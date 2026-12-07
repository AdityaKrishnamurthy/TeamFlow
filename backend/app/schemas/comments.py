import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class CommentCreateRequest(BaseModel):
    """Payload for creating a comment on a task."""

    body: str = Field(min_length=1, max_length=10000)

    @field_validator("body")
    @classmethod
    def normalize_body(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Comment body cannot be blank")
        return cleaned


class CommentUpdateRequest(BaseModel):
    """Payload for editing an existing comment."""

    body: str = Field(min_length=1, max_length=10000)

    @field_validator("body")
    @classmethod
    def normalize_body(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Comment body cannot be blank")
        return cleaned


class CommentResponse(BaseModel):
    """Serialized task comment including optional author name."""

    id: uuid.UUID
    task_id: uuid.UUID
    author_id: uuid.UUID | None
    author_name: str | None
    body: str
    edited_at: datetime | None
    created_at: datetime
    updated_at: datetime


class CommentPageResponse(BaseModel):
    """Cursor-paginated comment list."""

    items: list[CommentResponse]
    next_cursor: str | None = None
