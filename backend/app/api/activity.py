import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.permissions import Action, ProjectContext, require
from app.schemas.activity import ActivityPageResponse
from app.services.activity import list_project_activity

router = APIRouter(prefix="/projects/{project_id}/activity", tags=["activity"])


@router.get("", response_model=ActivityPageResponse)
async def list_activity_endpoint(
    ctx: Annotated[ProjectContext, Depends(require(Action.PROJECT_VIEW))],
    db: Annotated[AsyncSession, Depends(get_db)],
    task_id: Annotated[uuid.UUID | None, Query()] = None,
    cursor: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ActivityPageResponse:
    """List project activity entries newest first with keyset cursor pagination."""
    items, next_cursor = await list_project_activity(
        db,
        project_id=ctx.project.id,
        task_id=task_id,
        cursor=cursor,
        limit=limit,
    )
    return ActivityPageResponse(items=items, next_cursor=next_cursor)
