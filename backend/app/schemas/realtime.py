import uuid

from pydantic import BaseModel


class PresenceUser(BaseModel):
    """A project member currently connected to the project board."""

    user_id: uuid.UUID
    name: str


class PresenceResponse(BaseModel):
    """List of active users currently viewing a project board."""

    project_id: uuid.UUID
    users: list[PresenceUser]
