import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import TaskPriority, TaskStatus


class TaskCreateRequest(BaseModel):
    """Payload for creating a new task inside a project."""

    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=10000)
    status: TaskStatus = TaskStatus.TODO
    priority: TaskPriority = TaskPriority.MEDIUM
    assignee_id: uuid.UUID | None = None
    due_date: datetime | None = None

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Task title cannot be blank")
        return cleaned


class TaskUpdateRequest(BaseModel):
    """Payload for updating task fields."""

    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=10000)
    status: TaskStatus | None = None
    priority: TaskPriority | None = None
    assignee_id: uuid.UUID | None = None
    due_date: datetime | None = None

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Task title cannot be blank")
        return cleaned


class TaskAssigneeSummary(BaseModel):
    """Lightweight assignee summary hydrated onto task responses."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    email: str


class TaskResponse(BaseModel):
    """Serialized task representation."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    title: str
    description: str | None
    status: TaskStatus
    priority: TaskPriority
    assignee_id: uuid.UUID | None
    assignee: TaskAssigneeSummary | None = None
    comment_count: int = 0
    due_date: datetime | None
    position: Decimal
    version: int
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class TaskMoveRequest(BaseModel):
    """Payload for moving a task to a column and fractional position between neighbors."""

    status: TaskStatus
    prev_task_id: uuid.UUID | None = None
    next_task_id: uuid.UUID | None = None


class TaskPageResponse(BaseModel):
    """Paginated list of tasks with an opaque pagination cursor."""

    items: list[TaskResponse]
    next_cursor: str | None = None
