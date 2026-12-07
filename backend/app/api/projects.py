import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request, status
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.core.idempotency import execute_idempotent
from app.db.redis import get_redis
from app.db.session import get_db
from app.models.user import User
from app.permissions import Action, ProjectContext, require
from app.schemas.projects import (
    MemberResponse,
    MemberRoleUpdateRequest,
    ProjectCreateRequest,
    ProjectResponse,
    ProjectUpdateRequest,
    TransferOwnershipRequest,
)
from app.services.projects import (
    create_project,
    delete_project,
    leave_project,
    list_project_members,
    list_user_projects,
    remove_member,
    transfer_project_ownership,
    update_member_role,
    update_project,
)

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
async def create_project_endpoint(
    request: Request,
    body: ProjectCreateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    redis: Annotated[Redis, Depends(get_redis)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ProjectResponse | JSONResponse:
    """Create a new project with the caller as its owner."""

    async def _run() -> ProjectResponse:
        return await create_project(
            db,
            owner=current_user,
            name=body.name,
            description=body.description,
        )

    return await execute_idempotent(
        request=request,
        db=db,
        redis=redis,
        user_id=current_user.id,
        idempotency_key=idempotency_key,
        request_body=body,
        status_code=status.HTTP_201_CREATED,
        execute=_run,
    )


@router.get("", response_model=list[ProjectResponse])
async def list_projects_endpoint(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[ProjectResponse]:
    """List projects where the authenticated user is a member."""
    return await list_user_projects(db, user=current_user)


@router.get("/{project_id}", response_model=ProjectResponse)
async def get_project_endpoint(
    ctx: Annotated[ProjectContext, Depends(require(Action.PROJECT_VIEW))],
) -> ProjectResponse:
    """Fetch a single project visible to its members."""
    return ProjectResponse(
        id=ctx.project.id,
        name=ctx.project.name,
        description=ctx.project.description,
        owner_id=ctx.project.owner_id,
        role=ctx.membership.role,
        created_at=ctx.project.created_at,
        updated_at=ctx.project.updated_at,
    )


@router.patch("/{project_id}", response_model=ProjectResponse)
async def update_project_endpoint(
    body: ProjectUpdateRequest,
    ctx: Annotated[ProjectContext, Depends(require(Action.PROJECT_UPDATE))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ProjectResponse:
    """Update a project's name or description (owner only)."""
    return await update_project(
        db,
        project=ctx.project,
        actor=ctx.user,
        role=ctx.membership.role,
        name=body.name,
        description=body.description,
        fields_set=set(body.model_fields_set),
    )


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project_endpoint(
    ctx: Annotated[ProjectContext, Depends(require(Action.PROJECT_DELETE))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Delete a project (owner only)."""
    await delete_project(db, project=ctx.project)


@router.get("/{project_id}/members", response_model=list[MemberResponse])
async def list_members_endpoint(
    ctx: Annotated[ProjectContext, Depends(require(Action.PROJECT_VIEW))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[MemberResponse]:
    """List all members of the project."""
    return await list_project_members(db, project_id=ctx.project.id)


@router.patch("/{project_id}/members/{user_id}", response_model=MemberResponse)
async def update_member_role_endpoint(
    user_id: uuid.UUID,
    body: MemberRoleUpdateRequest,
    ctx: Annotated[ProjectContext, Depends(require(Action.MEMBER_MANAGE))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> MemberResponse:
    """Update a member's role to another role strictly below the caller's role."""
    return await update_member_role(
        db,
        project=ctx.project,
        actor_membership=ctx.membership,
        target_user_id=user_id,
        new_role=body.role,
    )


@router.delete("/{project_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member_endpoint(
    user_id: uuid.UUID,
    ctx: Annotated[ProjectContext, Depends(require(Action.MEMBER_MANAGE))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Remove a member whose role is strictly below the caller's role."""
    await remove_member(
        db,
        project=ctx.project,
        actor_membership=ctx.membership,
        target_user_id=user_id,
    )


@router.post("/{project_id}/leave", status_code=status.HTTP_204_NO_CONTENT)
async def leave_project_endpoint(
    ctx: Annotated[ProjectContext, Depends(require(Action.PROJECT_VIEW))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Leave the project (forbidden for the sole owner until ownership is transferred)."""
    await leave_project(db, project=ctx.project, membership=ctx.membership)


@router.post("/{project_id}/transfer-ownership", response_model=ProjectResponse)
async def transfer_ownership_endpoint(
    body: TransferOwnershipRequest,
    ctx: Annotated[ProjectContext, Depends(require(Action.PROJECT_TRANSFER_OWNERSHIP))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ProjectResponse:
    """Transfer project ownership to another existing member (owner only)."""
    return await transfer_project_ownership(
        db,
        project=ctx.project,
        owner_membership=ctx.membership,
        new_owner_id=body.new_owner_id,
    )
