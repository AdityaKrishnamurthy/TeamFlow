import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.task import Comment
from app.models.user import User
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
    task_id: uuid.UUID,
    author: User,
    body: str,
) -> CommentResponse:
    """Create a comment attached to a task."""
    comment = Comment(task_id=task_id, author_id=author.id, body=body)
    db.add(comment)
    await db.commit()
    await db.refresh(comment)
    return _to_comment_response(comment, author.name)


async def list_comments(db: AsyncSession, *, task_id: uuid.UUID) -> list[CommentResponse]:
    """List comments for a task chronologically (oldest first)."""
    rows = (
        await db.execute(
            select(Comment, User.name)
            .outerjoin(User, User.id == Comment.author_id)
            .where(Comment.task_id == task_id)
            .order_by(Comment.created_at.asc(), Comment.id.asc())
        )
    ).all()
    return [_to_comment_response(comment, author_name) for comment, author_name in rows]


async def update_comment(
    db: AsyncSession,
    *,
    comment: Comment,
    author_name: str,
    body: str,
) -> CommentResponse:
    """Edit a comment's body and record edited_at."""
    comment.body = body
    comment.edited_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(comment)
    return _to_comment_response(comment, author_name)


async def delete_comment(db: AsyncSession, *, comment: Comment) -> None:
    """Delete a comment."""
    await db.delete(comment)
    await db.commit()
