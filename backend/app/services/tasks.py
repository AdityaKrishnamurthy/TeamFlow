import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, NoReturn

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ProblemDetailError
from app.models.enums import TaskPriority, TaskStatus
from app.models.project import ProjectMember
from app.models.task import Task
from app.schemas.tasks import TaskResponse

POSITION_STEP = Decimal("1000")


def format_etag(version: int) -> str:
    """Format an integer task version as a quoted RFC 7232 ETag."""
    return f'"{version}"'


def parse_if_match(if_match: str | None) -> int:
    """Parse an If-Match header into an integer version, raising 428 or 400 on error."""
    if if_match is None or not if_match.strip():
        raise ProblemDetailError(
            status_code=428,
            title="Precondition required",
            detail="If-Match header with the current task version is required.",
            error_type="https://teamflow.dev/problems/precondition-required",
        )

    cleaned = if_match.strip()
    if cleaned.startswith("W/"):
        cleaned = cleaned[2:].strip()
    if cleaned.startswith('"') and cleaned.endswith('"') and len(cleaned) >= 2:
        cleaned = cleaned[1:-1]

    if not cleaned.isdigit() or int(cleaned) < 1:
        raise ProblemDetailError(
            status_code=400,
            title="Invalid If-Match header",
            detail='If-Match must be a quoted positive integer version (e.g. "1").',
            error_type="https://teamflow.dev/problems/invalid-if-match",
        )
    return int(cleaned)


async def validate_project_assignee(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    assignee_id: uuid.UUID | None,
) -> None:
    """Ensure a task assignee is a member of the project (422 otherwise)."""
    if assignee_id is None:
        return

    member = (
        await db.execute(
            select(ProjectMember.user_id).where(
                ProjectMember.project_id == project_id,
                ProjectMember.user_id == assignee_id,
            )
        )
    ).scalar_one_or_none()
    if member is None:
        raise ProblemDetailError(
            status_code=422,
            title="Invalid assignee",
            detail="Assignee must be a member of the project.",
            error_type="https://teamflow.dev/problems/invalid-assignee",
        )


async def create_task(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    creator_id: uuid.UUID,
    title: str,
    description: str | None,
    status: TaskStatus,
    priority: TaskPriority,
    assignee_id: uuid.UUID | None,
    due_date: datetime | None,
) -> Task:
    """Create a task at the bottom of the requested status column."""
    await validate_project_assignee(db, project_id=project_id, assignee_id=assignee_id)

    max_pos = (
        await db.execute(
            select(func.max(Task.position)).where(
                Task.project_id == project_id,
                Task.status == status,
            )
        )
    ).scalar_one()
    next_position = POSITION_STEP if max_pos is None else Decimal(max_pos) + POSITION_STEP

    task = Task(
        project_id=project_id,
        title=title,
        description=description,
        status=status,
        priority=priority,
        assignee_id=assignee_id,
        due_date=due_date,
        position=next_position,
        created_by=creator_id,
    )
    db.add(task)
    await db.commit()
    await db.refresh(task)
    return task


async def list_tasks(db: AsyncSession, *, project_id: uuid.UUID) -> list[Task]:
    """List all tasks in a project ordered by status and board position."""
    rows = (
        (
            await db.execute(
                select(Task)
                .where(Task.project_id == project_id)
                .order_by(Task.status.asc(), Task.position.asc(), Task.id.asc())
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


async def get_task_or_404(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    task_id: uuid.UUID,
) -> Task:
    """Load a task within a project or raise 404."""
    task = (
        await db.execute(select(Task).where(Task.id == task_id, Task.project_id == project_id))
    ).scalar_one_or_none()
    if task is None:
        raise ProblemDetailError(
            status_code=404,
            title="Task not found",
            detail="Task not found.",
            error_type="https://teamflow.dev/problems/task-not-found",
        )
    return task


def _raise_version_conflict(current_task: Task) -> NoReturn:
    current_payload = to_task_response(current_task).model_dump(mode="json")
    raise ProblemDetailError(
        status_code=409,
        title="Task version conflict",
        detail=(
            f"Task was updated concurrently (current version is {current_task.version}). "
            "Refresh and retry."
        ),
        error_type="https://teamflow.dev/problems/version-conflict",
        headers={"ETag": format_etag(current_task.version)},
        extra={"current": current_payload},
    )


async def update_task_fields(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    task_id: uuid.UUID,
    expected_version: int,
    title: str | None,
    description: str | None,
    status: TaskStatus | None,
    priority: TaskPriority | None,
    assignee_id: uuid.UUID | None,
    due_date: datetime | None,
    fields_set: set[str],
) -> Task:
    """Atomically update task fields only if the task's version matches expected_version."""
    existing = await get_task_or_404(db, project_id=project_id, task_id=task_id)

    if "assignee_id" in fields_set:
        await validate_project_assignee(db, project_id=project_id, assignee_id=assignee_id)

    values: dict[str, Any] = {
        "version": Task.version + 1,
        "updated_at": datetime.now(UTC),
    }
    if "title" in fields_set and title is not None:
        values["title"] = title
    if "description" in fields_set:
        values["description"] = description
    if "status" in fields_set and status is not None:
        values["status"] = status
    if "priority" in fields_set and priority is not None:
        values["priority"] = priority
    if "assignee_id" in fields_set:
        values["assignee_id"] = assignee_id
    if "due_date" in fields_set:
        values["due_date"] = due_date

    updated = (
        await db.execute(
            update(Task)
            .where(
                Task.id == existing.id,
                Task.project_id == project_id,
                Task.version == expected_version,
            )
            .values(**values)
            .returning(Task)
        )
    ).scalar_one_or_none()

    if updated is None:
        await db.rollback()
        current = await get_task_or_404(db, project_id=project_id, task_id=task_id)
        _raise_version_conflict(current)

    await db.commit()
    await db.refresh(updated)
    return updated


async def delete_task(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    task_id: uuid.UUID,
) -> None:
    """Delete a task inside the given project."""
    task = await get_task_or_404(db, project_id=project_id, task_id=task_id)
    await db.delete(task)
    await db.commit()


def to_task_response(task: Task) -> TaskResponse:
    """Convert a Task ORM model to its API response schema."""
    return TaskResponse.model_validate(task)
