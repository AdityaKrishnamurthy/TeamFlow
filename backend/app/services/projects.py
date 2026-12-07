import uuid
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ProblemDetailError
from app.models.activity import ActivityLog
from app.models.enums import ProjectRole
from app.models.project import Project, ProjectMember
from app.models.task import Task
from app.models.user import User
from app.permissions import ROLE_RANK, can_assign_role, can_leave_project, can_manage_role
from app.schemas.projects import MemberResponse, ProjectResponse


def _to_project_response(project: Project, role: ProjectRole) -> ProjectResponse:
    return ProjectResponse(
        id=project.id,
        name=project.name,
        description=project.description,
        owner_id=project.owner_id,
        role=role,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


async def create_project(
    db: AsyncSession,
    *,
    owner: User,
    name: str,
    description: str | None,
) -> ProjectResponse:
    """Create a project, assign the creator as owner, and log the creation."""
    project = Project(name=name.strip(), description=description, owner_id=owner.id)
    db.add(project)
    await db.flush()

    membership = ProjectMember(
        project_id=project.id,
        user_id=owner.id,
        role=ProjectRole.OWNER,
    )
    activity = ActivityLog(
        project_id=project.id,
        actor_id=owner.id,
        entity_type="project",
        entity_id=project.id,
        action="project.created",
        meta={"name": project.name},
    )
    db.add_all([membership, activity])
    await db.commit()
    await db.refresh(project)
    return _to_project_response(project, ProjectRole.OWNER)


async def list_user_projects(db: AsyncSession, *, user: User) -> list[ProjectResponse]:
    """Return all projects the user belongs to, newest first."""
    rows = (
        await db.execute(
            select(Project, ProjectMember.role)
            .join(ProjectMember, ProjectMember.project_id == Project.id)
            .where(ProjectMember.user_id == user.id)
            .order_by(Project.created_at.desc())
        )
    ).all()
    return [_to_project_response(project, role) for project, role in rows]


async def update_project(
    db: AsyncSession,
    *,
    project: Project,
    actor: User,
    role: ProjectRole,
    name: str | None,
    description: str | None,
    fields_set: set[str],
) -> ProjectResponse:
    """Update project fields and record an activity log entry in the same transaction."""
    changes: dict[str, Any] = {}
    if "name" in fields_set and name is not None and name != project.name:
        changes["name"] = [project.name, name]
        project.name = name
    if "description" in fields_set and description != project.description:
        changes["description"] = [project.description, description]
        project.description = description

    if changes:
        db.add(
            ActivityLog(
                project_id=project.id,
                actor_id=actor.id,
                entity_type="project",
                entity_id=project.id,
                action="project.updated",
                meta=changes,
            )
        )
        await db.commit()
        await db.refresh(project)

    return _to_project_response(project, role)


async def delete_project(db: AsyncSession, *, project: Project) -> None:
    """Delete a project (cascading to memberships, tasks, comments, invites, logs)."""
    await db.delete(project)
    await db.commit()


async def list_project_members(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
) -> list[MemberResponse]:
    """List members of a project ordered by highest role then join time."""
    rows = (
        await db.execute(
            select(ProjectMember, User)
            .join(User, User.id == ProjectMember.user_id)
            .where(ProjectMember.project_id == project_id)
            .order_by(ProjectMember.created_at.asc())
        )
    ).all()
    members = [
        MemberResponse(
            user_id=user.id,
            email=user.email,
            name=user.name,
            role=member.role,
            joined_at=member.created_at,
        )
        for member, user in rows
    ]
    members.sort(key=lambda m: (-ROLE_RANK[m.role], m.joined_at))
    return members


async def update_member_role(
    db: AsyncSession,
    *,
    project: Project,
    actor_membership: ProjectMember,
    target_user_id: uuid.UUID,
    new_role: ProjectRole,
) -> MemberResponse:
    """Change another member's role if both current and target roles are below actor's role."""
    row = (
        await db.execute(
            select(ProjectMember, User)
            .join(User, User.id == ProjectMember.user_id)
            .where(
                ProjectMember.project_id == project.id,
                ProjectMember.user_id == target_user_id,
            )
        )
    ).one_or_none()
    if row is None:
        raise ProblemDetailError(
            status_code=404,
            title="Member not found",
            detail="Member not found in this project.",
            error_type="https://teamflow.dev/problems/member-not-found",
        )

    target_membership, target_user = row
    if not can_manage_role(actor_membership.role, target_membership.role):
        raise ProblemDetailError(
            status_code=403,
            title="Forbidden",
            detail="You cannot change the role of a member with equal or higher role.",
            error_type="https://teamflow.dev/problems/forbidden",
        )
    if not can_assign_role(actor_membership.role, new_role):
        raise ProblemDetailError(
            status_code=403,
            title="Forbidden",
            detail="You cannot assign a role equal to or higher than your own.",
            error_type="https://teamflow.dev/problems/forbidden",
        )

    if target_membership.role != new_role:
        old_role = target_membership.role
        target_membership.role = new_role
        db.add(
            ActivityLog(
                project_id=project.id,
                actor_id=actor_membership.user_id,
                entity_type="project_member",
                entity_id=target_user.id,
                action="member.role_changed",
                meta={
                    "user_id": str(target_user.id),
                    "role": [old_role.value, new_role.value],
                },
            )
        )
        await db.commit()
        await db.refresh(target_membership)

    return MemberResponse(
        user_id=target_user.id,
        email=target_user.email,
        name=target_user.name,
        role=target_membership.role,
        joined_at=target_membership.created_at,
    )


async def remove_member(
    db: AsyncSession,
    *,
    project: Project,
    actor_membership: ProjectMember,
    target_user_id: uuid.UUID,
) -> None:
    """Remove a member strictly below the actor's role and unassign their project tasks."""
    target_membership = (
        await db.execute(
            select(ProjectMember).where(
                ProjectMember.project_id == project.id,
                ProjectMember.user_id == target_user_id,
            )
        )
    ).scalar_one_or_none()
    if target_membership is None:
        raise ProblemDetailError(
            status_code=404,
            title="Member not found",
            detail="Member not found in this project.",
            error_type="https://teamflow.dev/problems/member-not-found",
        )

    if not can_manage_role(actor_membership.role, target_membership.role):
        raise ProblemDetailError(
            status_code=403,
            title="Forbidden",
            detail="You cannot remove a member with equal or higher role.",
            error_type="https://teamflow.dev/problems/forbidden",
        )

    removed_role = target_membership.role
    await db.execute(
        update(Task)
        .where(Task.project_id == project.id, Task.assignee_id == target_user_id)
        .values(assignee_id=None)
    )
    await db.delete(target_membership)
    db.add(
        ActivityLog(
            project_id=project.id,
            actor_id=actor_membership.user_id,
            entity_type="project_member",
            entity_id=target_user_id,
            action="member.removed",
            meta={"user_id": str(target_user_id), "role": removed_role.value},
        )
    )
    await db.commit()


async def leave_project(
    db: AsyncSession,
    *,
    project: Project,
    membership: ProjectMember,
) -> None:
    """Allow any non-owner member to leave the project."""
    if not can_leave_project(membership.role):
        raise ProblemDetailError(
            status_code=409,
            title="Owner cannot leave project",
            detail="Transfer project ownership to another member before leaving.",
            error_type="https://teamflow.dev/problems/owner-cannot-leave",
        )

    user_id = membership.user_id
    await db.execute(
        update(Task)
        .where(Task.project_id == project.id, Task.assignee_id == user_id)
        .values(assignee_id=None)
    )
    await db.delete(membership)
    db.add(
        ActivityLog(
            project_id=project.id,
            actor_id=user_id,
            entity_type="project_member",
            entity_id=user_id,
            action="member.left",
            meta={"user_id": str(user_id)},
        )
    )
    await db.commit()


async def transfer_project_ownership(
    db: AsyncSession,
    *,
    project: Project,
    owner_membership: ProjectMember,
    new_owner_id: uuid.UUID,
) -> ProjectResponse:
    """Atomically transfer project ownership to another existing member."""
    if new_owner_id == owner_membership.user_id:
        raise ProblemDetailError(
            status_code=422,
            title="Invalid ownership transfer",
            detail="You already own this project.",
            error_type="https://teamflow.dev/problems/invalid-ownership-transfer",
        )

    target_membership = (
        await db.execute(
            select(ProjectMember).where(
                ProjectMember.project_id == project.id,
                ProjectMember.user_id == new_owner_id,
            )
        )
    ).scalar_one_or_none()
    if target_membership is None:
        raise ProblemDetailError(
            status_code=422,
            title="Member not found",
            detail="New owner must already be a member of this project.",
            error_type="https://teamflow.dev/problems/member-not-found",
        )

    project.owner_id = new_owner_id
    target_membership.role = ProjectRole.OWNER
    owner_membership.role = ProjectRole.ADMIN
    db.add(
        ActivityLog(
            project_id=project.id,
            actor_id=owner_membership.user_id,
            entity_type="project",
            entity_id=project.id,
            action="project.ownership_transferred",
            meta={
                "from_user_id": str(owner_membership.user_id),
                "to_user_id": str(new_owner_id),
            },
        )
    )
    await db.commit()
    await db.refresh(project)
    return _to_project_response(project, owner_membership.role)
