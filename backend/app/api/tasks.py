import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.idempotency import execute_idempotent
from app.db.redis import get_redis
from app.db.session import get_db
from app.models.enums import TaskPriority, TaskStatus
from app.permissions import Action, ProjectContext, require
from app.schemas.tasks import (
    TaskCreateRequest,
    TaskMoveRequest,
    TaskPageResponse,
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
    to_single_task_response,
    update_task_fields,
)

router = APIRouter(prefix="/projects/{project_id}/tasks", tags=["tasks"])


@router.post("", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
async def create_task_endpoint(
    request: Request,
    body: TaskCreateRequest,
    response: Response,
    ctx: Annotated[ProjectContext, Depends(require(Action.TASK_CREATE))],
    db: Annotated[AsyncSession, Depends(get_db)],
    redis: Annotated[Redis, Depends(get_redis)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> TaskResponse | JSONResponse:
    """Create a task in the project."""

    async def _run() -> TaskResponse:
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
        return await to_single_task_response(db, task)

    result = await execute_idempotent(
        request=request,
        db=db,
        redis=redis,
        user_id=ctx.user.id,
        idempotency_key=idempotency_key,
        request_body=body,
        status_code=status.HTTP_201_CREATED,
        execute=_run,
        headers_from_payload=lambda payload: (
            {"ETag": format_etag(int(payload["version"]))} if "version" in payload else {}
        ),
    )
    if isinstance(result, TaskResponse):
        response.headers["ETag"] = format_etag(result.version)
    return result


@router.get("", response_model=TaskPageResponse)
async def list_tasks_endpoint(
    ctx: Annotated[ProjectContext, Depends(require(Action.PROJECT_VIEW))],
    db: Annotated[AsyncSession, Depends(get_db)],
    q: Annotated[str | None, Query()] = None,
    status_filter: Annotated[TaskStatus | None, Query(alias="status")] = None,
    assignee: Annotated[uuid.UUID | None, Query()] = None,
    priority: Annotated[TaskPriority | None, Query()] = None,
    sort: Annotated[
        Literal["position", "created_at", "due_date", "priority", "relevance"] | None,
        Query(),
    ] = None,
    cursor: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> TaskPageResponse:
    """List and filter tasks in the project with keyset cursor pagination."""
    items, next_cursor = await list_tasks(
        db,
        project_id=ctx.project.id,
        q=q,
        status=status_filter,
        assignee_id=assignee,
        priority=priority,
        sort=sort,
        cursor=cursor,
        limit=limit,
    )
    return TaskPageResponse(items=items, next_cursor=next_cursor)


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
    return await to_single_task_response(db, task)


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
    return await to_single_task_response(db, task)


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
    return await to_single_task_response(db, task)
