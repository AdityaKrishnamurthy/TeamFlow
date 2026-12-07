import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.auth.tokens import decode_access_token
from app.core.config import Settings
from app.core.errors import ProblemDetailError
from app.db.session import get_db
from app.models.enums import ProjectRole
from app.models.project import Project, ProjectMember
from app.models.task import Comment, Task
from app.models.user import User


class Action(StrEnum):
    """Project-scoped actions enforced by the central permission layer."""

    PROJECT_VIEW = "project:view"
    PROJECT_UPDATE = "project:update"
    PROJECT_DELETE = "project:delete"
    PROJECT_TRANSFER_OWNERSHIP = "project:transfer_ownership"
    MEMBER_INVITE = "member:invite"
    MEMBER_MANAGE = "member:manage"
    TASK_CREATE = "task:create"
    TASK_EDIT = "task:edit"
    TASK_MOVE = "task:move"
    TASK_DELETE = "task:delete"
    COMMENT_CREATE = "comment:create"
    COMMENT_EDIT_OWN = "comment:edit_own"
    COMMENT_DELETE_OWN = "comment:delete_own"
    COMMENT_DELETE_ANY = "comment:delete_any"


ROLE_RANK: dict[ProjectRole, int] = {
    ProjectRole.VIEWER: 0,
    ProjectRole.MEMBER: 1,
    ProjectRole.ADMIN: 2,
    ProjectRole.OWNER: 3,
}

_VIEWER_ACTIONS: frozenset[Action] = frozenset(
    {
        Action.PROJECT_VIEW,
    }
)

_MEMBER_ACTIONS: frozenset[Action] = _VIEWER_ACTIONS | frozenset(
    {
        Action.TASK_CREATE,
        Action.TASK_EDIT,
        Action.TASK_MOVE,
        Action.COMMENT_CREATE,
        Action.COMMENT_EDIT_OWN,
        Action.COMMENT_DELETE_OWN,
    }
)

_ADMIN_ACTIONS: frozenset[Action] = _MEMBER_ACTIONS | frozenset(
    {
        Action.TASK_DELETE,
        Action.COMMENT_DELETE_ANY,
        Action.MEMBER_INVITE,
        Action.MEMBER_MANAGE,
    }
)

_OWNER_ACTIONS: frozenset[Action] = _ADMIN_ACTIONS | frozenset(
    {
        Action.PROJECT_UPDATE,
        Action.PROJECT_DELETE,
        Action.PROJECT_TRANSFER_OWNERSHIP,
    }
)

ROLE_PERMISSIONS: dict[ProjectRole, frozenset[Action]] = {
    ProjectRole.VIEWER: _VIEWER_ACTIONS,
    ProjectRole.MEMBER: _MEMBER_ACTIONS,
    ProjectRole.ADMIN: _ADMIN_ACTIONS,
    ProjectRole.OWNER: _OWNER_ACTIONS,
}


@dataclass(frozen=True, slots=True)
class ProjectContext:
    """Authorized project, membership, and acting user returned by require(action)."""

    project: Project
    membership: ProjectMember
    user: User


def has_permission(role: ProjectRole, action: Action) -> bool:
    """Return True if the given project role grants the requested action."""
    return action in ROLE_PERMISSIONS[role]


def can_manage_role(actor_role: ProjectRole, target_role: ProjectRole) -> bool:
    """Return True if actor_role outranks target_role (strictly below own)."""
    return ROLE_RANK[target_role] < ROLE_RANK[actor_role]


def can_assign_role(actor_role: ProjectRole, new_role: ProjectRole) -> bool:
    """Return True if actor_role can invite or set a member to new_role."""
    return new_role != ProjectRole.OWNER and ROLE_RANK[new_role] < ROLE_RANK[actor_role]


def can_leave_project(role: ProjectRole) -> bool:
    """Return True if a member with the given role can leave without transferring ownership."""
    return role != ProjectRole.OWNER


def require(action: Action) -> Callable[..., Awaitable[ProjectContext]]:
    """Build a FastAPI dependency that enforces project membership and action RBAC."""

    async def _authorize(
        project_id: uuid.UUID,
        current_user: Annotated[User, Depends(get_current_user)],
        db: Annotated[AsyncSession, Depends(get_db)],
    ) -> ProjectContext:
        row = (
            await db.execute(
                select(Project, ProjectMember)
                .join(ProjectMember, ProjectMember.project_id == Project.id)
                .where(
                    Project.id == project_id,
                    ProjectMember.user_id == current_user.id,
                )
            )
        ).one_or_none()

        if row is None:
            raise ProblemDetailError(
                status_code=404,
                title="Project not found",
                detail="Project not found.",
                error_type="https://teamflow.dev/problems/project-not-found",
            )

        project, membership = row
        if not has_permission(membership.role, action):
            raise ProblemDetailError(
                status_code=403,
                title="Forbidden",
                detail=f"Role '{membership.role.value}' does not allow '{action.value}'.",
                error_type="https://teamflow.dev/problems/forbidden",
            )

        return ProjectContext(project=project, membership=membership, user=current_user)

    return _authorize


@dataclass(frozen=True, slots=True)
class TaskContext:
    """Authorized task, project, membership, and acting user returned by require_task."""

    task: Task
    project: Project
    membership: ProjectMember
    user: User


@dataclass(frozen=True, slots=True)
class CommentContext:
    """Authorized comment, task, project, membership, and acting user."""

    comment: Comment
    task: Task
    project: Project
    membership: ProjectMember
    user: User


def require_task(action: Action) -> Callable[..., Awaitable[TaskContext]]:
    """Authorize access to a task route where project_id is resolved from task_id."""

    async def _authorize(
        task_id: uuid.UUID,
        current_user: Annotated[User, Depends(get_current_user)],
        db: Annotated[AsyncSession, Depends(get_db)],
    ) -> TaskContext:
        row = (
            await db.execute(
                select(Task, Project, ProjectMember)
                .join(Project, Project.id == Task.project_id)
                .join(ProjectMember, ProjectMember.project_id == Project.id)
                .where(
                    Task.id == task_id,
                    ProjectMember.user_id == current_user.id,
                )
            )
        ).one_or_none()

        if row is None:
            raise ProblemDetailError(
                status_code=404,
                title="Task not found",
                detail="Task not found.",
                error_type="https://teamflow.dev/problems/task-not-found",
            )

        task, project, membership = row
        if not has_permission(membership.role, action):
            raise ProblemDetailError(
                status_code=403,
                title="Forbidden",
                detail=f"Role '{membership.role.value}' does not allow '{action.value}'.",
                error_type="https://teamflow.dev/problems/forbidden",
            )

        return TaskContext(task=task, project=project, membership=membership, user=current_user)

    return _authorize


def require_comment_edit() -> Callable[..., Awaitable[CommentContext]]:
    """Authorize comment edits (author only, excluding viewers)."""

    async def _authorize(
        comment_id: uuid.UUID,
        current_user: Annotated[User, Depends(get_current_user)],
        db: Annotated[AsyncSession, Depends(get_db)],
    ) -> CommentContext:
        row = (
            await db.execute(
                select(Comment, Task, Project, ProjectMember)
                .join(Task, Task.id == Comment.task_id)
                .join(Project, Project.id == Task.project_id)
                .join(ProjectMember, ProjectMember.project_id == Project.id)
                .where(
                    Comment.id == comment_id,
                    ProjectMember.user_id == current_user.id,
                )
            )
        ).one_or_none()

        if row is None:
            raise ProblemDetailError(
                status_code=404,
                title="Comment not found",
                detail="Comment not found.",
                error_type="https://teamflow.dev/problems/comment-not-found",
            )

        comment, task, project, membership = row
        if (
            not has_permission(membership.role, Action.COMMENT_EDIT_OWN)
            or comment.author_id != current_user.id
        ):
            raise ProblemDetailError(
                status_code=403,
                title="Forbidden",
                detail="Only the comment author can edit this comment.",
                error_type="https://teamflow.dev/problems/forbidden",
            )

        return CommentContext(
            comment=comment,
            task=task,
            project=project,
            membership=membership,
            user=current_user,
        )

    return _authorize


def require_comment_delete() -> Callable[..., Awaitable[CommentContext]]:
    """Authorize comment deletion (own comment for member+, any comment for admin/owner)."""

    async def _authorize(
        comment_id: uuid.UUID,
        current_user: Annotated[User, Depends(get_current_user)],
        db: Annotated[AsyncSession, Depends(get_db)],
    ) -> CommentContext:
        row = (
            await db.execute(
                select(Comment, Task, Project, ProjectMember)
                .join(Task, Task.id == Comment.task_id)
                .join(Project, Project.id == Task.project_id)
                .join(ProjectMember, ProjectMember.project_id == Project.id)
                .where(
                    Comment.id == comment_id,
                    ProjectMember.user_id == current_user.id,
                )
            )
        ).one_or_none()

        if row is None:
            raise ProblemDetailError(
                status_code=404,
                title="Comment not found",
                detail="Comment not found.",
                error_type="https://teamflow.dev/problems/comment-not-found",
            )

        comment, task, project, membership = row
        can_delete_any = has_permission(membership.role, Action.COMMENT_DELETE_ANY)
        can_delete_own = (
            has_permission(membership.role, Action.COMMENT_DELETE_OWN)
            and comment.author_id == current_user.id
        )
        if not (can_delete_any or can_delete_own):
            raise ProblemDetailError(
                status_code=403,
                title="Forbidden",
                detail="You do not have permission to delete this comment.",
                error_type="https://teamflow.dev/problems/forbidden",
            )

        return CommentContext(
            comment=comment,
            task=task,
            project=project,
            membership=membership,
            user=current_user,
        )

    return _authorize


class WebSocketAuthError(Exception):
    """Raised when WebSocket handshake auth or project authorization fails."""

    def __init__(self, code: int, reason: str) -> None:
        self.code = code
        self.reason = reason
        super().__init__(reason)


async def authorize_ws_project_access(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    token: str | None,
    settings: Settings,
) -> ProjectContext:
    """Validate JWT access token and PROJECT_VIEW permission before accepting a WebSocket."""
    if not token:
        raise WebSocketAuthError(4401, "Missing access token.")

    try:
        claims = decode_access_token(token, settings)
    except ProblemDetailError as exc:
        raise WebSocketAuthError(4401, exc.detail) from exc

    user = (await db.execute(select(User).where(User.id == claims.user_id))).scalar_one_or_none()
    if user is None:
        raise WebSocketAuthError(4401, "User not found.")

    row = (
        await db.execute(
            select(Project, ProjectMember)
            .join(ProjectMember, ProjectMember.project_id == Project.id)
            .where(
                Project.id == project_id,
                ProjectMember.user_id == user.id,
            )
        )
    ).one_or_none()

    if row is None:
        raise WebSocketAuthError(4403, "Project access forbidden.")

    project, membership = row
    if not has_permission(membership.role, Action.PROJECT_VIEW):
        raise WebSocketAuthError(4403, "Project view permission required.")

    return ProjectContext(project=project, membership=membership, user=user)
