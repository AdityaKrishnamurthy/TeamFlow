import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request, status
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_app_settings, get_current_user
from app.core.config import Settings
from app.core.idempotency import execute_idempotent
from app.db.redis import get_redis
from app.db.session import get_db
from app.models.user import User
from app.permissions import Action, ProjectContext, require
from app.schemas.invitations import (
    InvitationCreateRequest,
    InvitationPreviewResponse,
    InvitationResponse,
)
from app.schemas.projects import ProjectResponse
from app.services.invitations import (
    accept_invitation,
    create_invitation,
    list_pending_invitations,
    preview_invitation,
    revoke_invitation,
)

router = APIRouter(prefix="/projects/{project_id}/invitations", tags=["invitations"])
public_router = APIRouter(prefix="/invitations", tags=["invitations"])


@router.post("", response_model=InvitationResponse, status_code=status.HTTP_201_CREATED)
async def create_invitation_endpoint(
    request: Request,
    body: InvitationCreateRequest,
    ctx: Annotated[ProjectContext, Depends(require(Action.MEMBER_INVITE))],
    db: Annotated[AsyncSession, Depends(get_db)],
    redis: Annotated[Redis, Depends(get_redis)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> InvitationResponse | JSONResponse:
    """Create a single-use expiring invitation for a teammate."""

    async def _run() -> InvitationResponse:
        return await create_invitation(
            db,
            project=ctx.project,
            inviter_membership=ctx.membership,
            email=body.email,
            role=body.role,
            settings=settings,
        )

    return await execute_idempotent(
        request=request,
        db=db,
        redis=redis,
        user_id=ctx.user.id,
        idempotency_key=idempotency_key,
        request_body=body,
        status_code=status.HTTP_201_CREATED,
        execute=_run,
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


@public_router.get("/{token}", response_model=InvitationPreviewResponse)
async def preview_invitation_endpoint(
    token: str,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> InvitationPreviewResponse:
    """Publicly preview an invitation before accepting it."""
    return await preview_invitation(db, raw_token=token)


@public_router.post("/{token}/accept", response_model=ProjectResponse)
async def accept_invitation_endpoint(
    token: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ProjectResponse:
    """Accept a project invitation as the matching authenticated user."""
    return await accept_invitation(db, raw_token=token, user=current_user)
