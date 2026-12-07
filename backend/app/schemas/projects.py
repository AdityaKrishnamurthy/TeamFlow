import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import ProjectRole


class ProjectCreateRequest(BaseModel):
    """Payload for creating a new project."""

    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Project name cannot be blank")
        return cleaned


class ProjectUpdateRequest(BaseModel):
    """Payload for renaming or updating a project description."""

    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Project name cannot be blank")
        return cleaned


class ProjectResponse(BaseModel):
    """Project summary returned to members, including the caller's role."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None
    owner_id: uuid.UUID
    role: ProjectRole
    created_at: datetime
    updated_at: datetime


class MemberResponse(BaseModel):
    """Project member record joined with user identity."""

    user_id: uuid.UUID
    email: str
    name: str
    role: ProjectRole
    joined_at: datetime


class MemberRoleUpdateRequest(BaseModel):
    """Payload for changing a project member's role."""

    role: ProjectRole


class TransferOwnershipRequest(BaseModel):
    """Payload for transferring project ownership to another member."""

    new_owner_id: uuid.UUID
