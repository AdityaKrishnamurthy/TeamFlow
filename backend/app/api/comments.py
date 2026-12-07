from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, status
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.idempotency import execute_idempotent
from app.db.redis import get_redis
from app.db.session import get_db
from app.permissions import (
    Action,
    CommentContext,
    TaskContext,
    require_comment_delete,
    require_comment_edit,
    require_task,
)
from app.schemas.comments import (
    CommentCreateRequest,
    CommentPageResponse,
    CommentResponse,
    CommentUpdateRequest,
)
from app.services.comments import create_comment, delete_comment, list_comments, update_comment

task_comments_router = APIRouter(prefix="/tasks/{task_id}/comments", tags=["comments"])
comments_router = APIRouter(prefix="/comments", tags=["comments"])


@task_comments_router.post("", response_model=CommentResponse, status_code=status.HTTP_201_CREATED)
async def create_comment_endpoint(
    request: Request,
    body: CommentCreateRequest,
    ctx: Annotated[TaskContext, Depends(require_task(Action.COMMENT_CREATE))],
    db: Annotated[AsyncSession, Depends(get_db)],
    redis: Annotated[Redis, Depends(get_redis)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> CommentResponse | JSONResponse:
    """Add a comment to a task."""

    async def _run() -> CommentResponse:
        return await create_comment(
            db,
            project_id=ctx.project.id,
            task_id=ctx.task.id,
            author=ctx.user,
            body=body.body,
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


@task_comments_router.get("", response_model=CommentPageResponse)
async def list_comments_endpoint(
    ctx: Annotated[TaskContext, Depends(require_task(Action.PROJECT_VIEW))],
    db: Annotated[AsyncSession, Depends(get_db)],
    cursor: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> CommentPageResponse:
    """List comments on a task with keyset cursor pagination."""
    items, next_cursor = await list_comments(db, task_id=ctx.task.id, cursor=cursor, limit=limit)
    return CommentPageResponse(items=items, next_cursor=next_cursor)


@comments_router.patch("/{comment_id}", response_model=CommentResponse)
async def update_comment_endpoint(
    body: CommentUpdateRequest,
    ctx: Annotated[CommentContext, Depends(require_comment_edit())],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> CommentResponse:
    """Edit the caller's own comment."""
    return await update_comment(
        db,
        project_id=ctx.project.id,
        actor_id=ctx.user.id,
        comment=ctx.comment,
        author_name=ctx.user.name,
        body=body.body,
    )


@comments_router.delete("/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_comment_endpoint(
    ctx: Annotated[CommentContext, Depends(require_comment_delete())],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Delete own comment (member+) or any comment (admin/owner)."""
    await delete_comment(
        db,
        project_id=ctx.project.id,
        actor_id=ctx.user.id,
        comment=ctx.comment,
    )
