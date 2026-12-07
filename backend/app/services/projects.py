from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity import ActivityLog
from app.models.enums import ProjectRole
from app.models.project import Project, ProjectMember
from app.models.user import User
from app.schemas.projects import ProjectResponse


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
