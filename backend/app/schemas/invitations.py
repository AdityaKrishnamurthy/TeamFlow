import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr

from app.models.enums import ProjectRole


class InvitationCreateRequest(BaseModel):
    """Payload for inviting a user by email with a project role."""

    email: EmailStr
    role: ProjectRole = ProjectRole.MEMBER


class InvitationResponse(BaseModel):
    """Pending invitation returned to project admins/owners."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    email: str
    role: ProjectRole
    invited_by: uuid.UUID | None
    expires_at: datetime
    accepted_at: datetime | None
    created_at: datetime
    accept_url: str | None = None


class InvitationPreviewResponse(BaseModel):
    """Public preview details shown before accepting an invitation."""

    project_id: uuid.UUID
    project_name: str
    inviter_name: str | None
    role: ProjectRole
    expires_at: datetime
