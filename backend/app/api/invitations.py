import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_app_settings
from app.core.config import Settings
from app.db.session import get_db
from app.permissions import Action, ProjectContext, require
from app.schemas.invitations import InvitationCreateRequest, InvitationResponse
from app.services.invitations import (
    create_invitation,
    list_pending_invitations,
    revoke_invitation,
)

router = APIRouter(prefix="/projects/{project_id}/invitations", tags=["invitations"])


@router.post("", response_model=InvitationResponse, status_code=status.HTTP_201_CREATED)
async def create_invitation_endpoint(
    body: InvitationCreateRequest,
    ctx: Annotated[ProjectContext, Depends(require(Action.MEMBER_INVITE))],
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> InvitationResponse:
    """Create a single-use expiring invitation for a teammate."""
    return await create_invitation(
        db,
        project=ctx.project,
        inviter_membership=ctx.membership,
        email=body.email,
        role=body.role,
        settings=settings,
    )


@router.get("", response_model=list[InvitationResponse])
async def list_invitations_endpoint(
    ctx: Annotated[ProjectContext, Depends(require(Action.MEMBER_INVITE))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[InvitationResponse]:
    """List pending invitations for the project."""
    return await list_pending_invitations(db, project_id=ctx.project.id)


@router.delete("/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_invitation_endpoint(
    invitation_id: uuid.UUID,
    ctx: Annotated[ProjectContext, Depends(require(Action.MEMBER_INVITE))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Revoke a pending invitation."""
    await revoke_invitation(
        db,
        project=ctx.project,
        actor_id=ctx.user.id,
        invitation_id=invitation_id,
    )
