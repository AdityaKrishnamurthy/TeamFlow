import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.permissions import Action, ProjectContext, require
from app.schemas.tasks import (
    TaskCreateRequest,
    TaskMoveRequest,
    TaskResponse,
    TaskUpdateRequest,
)
from app.services.tasks import (
    create_task,
    delete_task,
    format_etag,
    get_task_or_404,
    list_tasks,
    move_task,
    parse_if_match,
    to_task_response,
    update_task_fields,
)

router = APIRouter(prefix="/projects/{project_id}/tasks", tags=["tasks"])


@router.post("", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
async def create_task_endpoint(
    body: TaskCreateRequest,
    response: Response,
    ctx: Annotated[ProjectContext, Depends(require(Action.TASK_CREATE))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TaskResponse:
    """Create a task in the project."""
    task = await create_task(
        db,
        project_id=ctx.project.id,
        creator_id=ctx.user.id,
        title=body.title,
        description=body.description,
        status=body.status,
        priority=body.priority,
        assignee_id=body.assignee_id,
        due_date=body.due_date,
    )
    response.headers["ETag"] = format_etag(task.version)
    return to_task_response(task)


@router.get("", response_model=list[TaskResponse])
async def list_tasks_endpoint(
    ctx: Annotated[ProjectContext, Depends(require(Action.PROJECT_VIEW))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[TaskResponse]:
    """List tasks in the project."""
    tasks = await list_tasks(db, project_id=ctx.project.id)
    return [to_task_response(t) for t in tasks]


@router.get("/{task_id}", response_model=TaskResponse)
async def get_task_endpoint(
    task_id: uuid.UUID,
    response: Response,
    ctx: Annotated[ProjectContext, Depends(require(Action.PROJECT_VIEW))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TaskResponse:
    """Fetch a single task in the project with its ETag version."""
    task = await get_task_or_404(db, project_id=ctx.project.id, task_id=task_id)
    response.headers["ETag"] = format_etag(task.version)
    return to_task_response(task)


@router.patch("/{task_id}", response_model=TaskResponse)
async def update_task_endpoint(
    task_id: uuid.UUID,
    body: TaskUpdateRequest,
    response: Response,
    ctx: Annotated[ProjectContext, Depends(require(Action.TASK_EDIT))],
    db: Annotated[AsyncSession, Depends(get_db)],
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> TaskResponse:
    """Update a task's fields using optimistic concurrency via If-Match."""
    expected_version = parse_if_match(if_match)
    task = await update_task_fields(
        db,
        project_id=ctx.project.id,
        task_id=task_id,
        actor_id=ctx.user.id,
        expected_version=expected_version,
        title=body.title,
        description=body.description,
        status=body.status,
        priority=body.priority,
        assignee_id=body.assignee_id,
        due_date=body.due_date,
        fields_set=set(body.model_fields_set),
    )
    response.headers["ETag"] = format_etag(task.version)
    return to_task_response(task)


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task_endpoint(
    task_id: uuid.UUID,
    ctx: Annotated[ProjectContext, Depends(require(Action.TASK_DELETE))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Delete a task (admin or owner only)."""
    await delete_task(db, project_id=ctx.project.id, task_id=task_id, actor_id=ctx.user.id)


@router.post("/{task_id}/move", response_model=TaskResponse)
async def move_task_endpoint(
    task_id: uuid.UUID,
    body: TaskMoveRequest,
    response: Response,
    ctx: Annotated[ProjectContext, Depends(require(Action.TASK_MOVE))],
    db: Annotated[AsyncSession, Depends(get_db)],
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> TaskResponse:
    """Move a task across columns or positions using fractional indexing."""
    expected_version = parse_if_match(if_match)
    task, _ = await move_task(
        db,
        project_id=ctx.project.id,
        task_id=task_id,
        actor_id=ctx.user.id,
        expected_version=expected_version,
        target_status=body.status,
        prev_task_id=body.prev_task_id,
        next_task_id=body.next_task_id,
    )
    response.headers["ETag"] = format_etag(task.version)
    return to_task_response(task)
