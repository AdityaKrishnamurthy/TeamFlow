import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.permissions import Action, ProjectContext, require
from app.schemas.activity import ActivityLogResponse
from app.services.activity import list_project_activity

router = APIRouter(prefix="/projects/{project_id}/activity", tags=["activity"])


@router.get("", response_model=list[ActivityLogResponse])
async def list_activity_endpoint(
    ctx: Annotated[ProjectContext, Depends(require(Action.PROJECT_VIEW))],
    db: Annotated[AsyncSession, Depends(get_db)],
    task_id: Annotated[uuid.UUID | None, Query()] = None,
) -> list[ActivityLogResponse]:
    """List project activity entries newest first."""
    return await list_project_activity(db, project_id=ctx.project.id, task_id=task_id)
