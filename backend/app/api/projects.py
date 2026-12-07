from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.permissions import Action, ProjectContext, require
from app.schemas.projects import (
    ProjectCreateRequest,
    ProjectResponse,
    ProjectUpdateRequest,
)
from app.services.projects import (
    create_project,
    delete_project,
    list_user_projects,
    update_project,
)

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
async def create_project_endpoint(
    body: ProjectCreateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ProjectResponse:
    """Create a new project with the caller as its owner."""
    return await create_project(
        db,
        owner=current_user,
        name=body.name,
        description=body.description,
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
