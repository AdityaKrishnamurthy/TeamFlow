import uuid
from datetime import UTC, datetime

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ProblemDetailError
from app.core.pagination import decode_cursor, encode_cursor
from app.models.activity import ActivityLog
from app.models.task import Comment
from app.models.user import User
from app.outbox import emit
from app.schemas.comments import CommentResponse


def _to_comment_response(comment: Comment, author_name: str | None) -> CommentResponse:
    return CommentResponse(
        id=comment.id,
        task_id=comment.task_id,
        author_id=comment.author_id,
        author_name=author_name,
        body=comment.body,
        edited_at=comment.edited_at,
        created_at=comment.created_at,
        updated_at=comment.updated_at,
    )


async def create_comment(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    task_id: uuid.UUID,
    author: User,
    body: str,
) -> CommentResponse:
    """Create a comment attached to a task and log the activity atomically."""
    comment = Comment(task_id=task_id, author_id=author.id, body=body)
    db.add(comment)
    await db.flush()
    db.add(
        ActivityLog(
            project_id=project_id,
            actor_id=author.id,
            entity_type="comment",
            entity_id=comment.id,
            action="comment.created",
            meta={"task_id": str(task_id)},
        )
    )
    resp = _to_comment_response(comment, author.name)
    emit(
        db,
        "comment.created",
        {
            "comment_id": str(comment.id),
            "task_id": str(task_id),
            "project_id": str(project_id),
            "author_id": str(author.id),
            "author_name": author.name,
            "body": body[:200],
        },
    )
    emit(
        db,
        "board.changed",
        {
            "project_id": str(project_id),
            "type": "comment.created",
            "version": None,
            "actor_id": str(author.id),
            "data": resp.model_dump(mode="json"),
        },
    )
    await db.commit()
    await db.refresh(comment)
    return _to_comment_response(comment, author.name)


async def list_comments(
    db: AsyncSession,
    *,
    task_id: uuid.UUID,
    cursor: str | None = None,
    limit: int = 50,
) -> tuple[list[CommentResponse], str | None]:
    """List comments for a task chronologically with keyset cursor pagination."""
    stmt = (
        select(Comment, User.name)
        .outerjoin(User, User.id == Comment.author_id)
        .where(Comment.task_id == task_id)
    )
    if cursor is not None:
        data = decode_cursor(cursor)
        try:
            cursor_dt = datetime.fromisoformat(str(data["v"]))
            cursor_id = uuid.UUID(str(data["id"]))
        except (KeyError, ValueError) as exc:
            raise ProblemDetailError(
                status_code=400,
                title="Invalid cursor",
                detail="Pagination cursor is malformed.",
                error_type="https://teamflow.dev/problems/invalid-cursor",
            ) from exc
        stmt = stmt.where(tuple_(Comment.created_at, Comment.id) > (cursor_dt, cursor_id))

    rows = (
        await db.execute(stmt.order_by(Comment.created_at.asc(), Comment.id.asc()).limit(limit + 1))
    ).all()
    has_more = len(rows) > limit
    page_rows = rows[:limit]
    items = [_to_comment_response(comment, author_name) for comment, author_name in page_rows]
    next_cursor = None
    if has_more and page_rows:
        last_comment = page_rows[-1][0]
        next_cursor = encode_cursor(
            {"v": last_comment.created_at.isoformat(), "id": str(last_comment.id)}
        )
    return items, next_cursor


async def update_comment(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    actor_id: uuid.UUID,
    comment: Comment,
    author_name: str,
    body: str,
) -> CommentResponse:
    """Edit a comment's body and record edited_at and activity."""
    comment.body = body
    comment.edited_at = datetime.now(UTC)
    db.add(
        ActivityLog(
            project_id=project_id,
            actor_id=actor_id,
            entity_type="comment",
            entity_id=comment.id,
            action="comment.updated",
            meta={"task_id": str(comment.task_id)},
        )
    )
    resp = _to_comment_response(comment, author_name)
    emit(
        db,
        "board.changed",
        {
            "project_id": str(project_id),
            "type": "comment.updated",
            "version": None,
            "actor_id": str(actor_id),
            "data": resp.model_dump(mode="json"),
        },
    )
    await db.commit()
    await db.refresh(comment)
    return _to_comment_response(comment, author_name)


async def delete_comment(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    actor_id: uuid.UUID,
    comment: Comment,
) -> None:
    """Delete a comment and log the deletion in the same transaction."""
    comment_id = comment.id
    task_id = comment.task_id
    await db.delete(comment)
    db.add(
        ActivityLog(
            project_id=project_id,
            actor_id=actor_id,
            entity_type="comment",
            entity_id=comment_id,
            action="comment.deleted",
            meta={"task_id": str(task_id)},
        )
    )
    emit(
        db,
        "board.changed",
        {
            "project_id": str(project_id),
            "type": "comment.deleted",
            "version": None,
            "actor_id": str(actor_id),
            "data": {"id": str(comment_id), "task_id": str(task_id)},
        },
    )
    await db.commit()
