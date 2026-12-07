import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, NoReturn

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ProblemDetailError
from app.models.activity import ActivityLog
from app.models.enums import TaskPriority, TaskStatus
from app.models.project import ProjectMember
from app.models.task import Task
from app.schemas.tasks import TaskResponse
from app.services.activity import serialize_diff_value

POSITION_STEP = Decimal("1000")
MIN_POSITION_GAP = Decimal("0.000001")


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
    await db.flush()
    db.add(
        ActivityLog(
            project_id=project_id,
            actor_id=creator_id,
            entity_type="task",
            entity_id=task.id,
            action="task.created",
            meta={
                "title": task.title,
                "status": task.status.value,
                "priority": task.priority.value,
            },
        )
    )
    await db.commit()
    await db.refresh(task)
    return task


async def list_tasks(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    q: str | None = None,
    status: TaskStatus | None = None,
    assignee_id: uuid.UUID | None = None,
    priority: TaskPriority | None = None,
    sort: str | None = None,
    cursor: str | None = None,
    limit: int = 50,
) -> tuple[list[Task], str | None]:
    """List tasks with Postgres full-text search, filters, and ranking."""
    offset = 0
    if cursor is not None:
        try:
            offset = max(int(cursor), 0)
        except ValueError as exc:
            raise ProblemDetailError(
                status_code=400,
                title="Invalid cursor",
                detail="Pagination cursor is malformed.",
                error_type="https://teamflow.dev/problems/invalid-cursor",
            ) from exc

    cleaned_q = q.strip() if q is not None else ""
    effective_sort = sort or ("relevance" if cleaned_q else "position")

    stmt = select(Task).where(Task.project_id == project_id)
    tsquery = None
    if cleaned_q:
        tsquery = func.websearch_to_tsquery("english", cleaned_q)
        stmt = stmt.where(Task.search_vector.op("@@")(tsquery))
    if status is not None:
        stmt = stmt.where(Task.status == status)
    if assignee_id is not None:
        stmt = stmt.where(Task.assignee_id == assignee_id)
    if priority is not None:
        stmt = stmt.where(Task.priority == priority)

    if effective_sort == "relevance" and tsquery is not None:
        rank = func.ts_rank(Task.search_vector, tsquery)
        stmt = stmt.order_by(rank.desc(), Task.id.desc())
    elif effective_sort == "created_at":
        stmt = stmt.order_by(Task.created_at.desc(), Task.id.desc())
    elif effective_sort == "due_date":
        stmt = stmt.order_by(Task.due_date.asc().nulls_last(), Task.id.asc())
    elif effective_sort == "priority":
        stmt = stmt.order_by(Task.priority.desc(), Task.position.asc(), Task.id.asc())
    else:
        stmt = stmt.order_by(Task.status.asc(), Task.position.asc(), Task.id.asc())

    rows = list((await db.execute(stmt.offset(offset).limit(limit + 1))).scalars().all())
    has_more = len(rows) > limit
    items = rows[:limit]
    next_cursor = str(offset + limit) if has_more else None
    return items, next_cursor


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
    actor_id: uuid.UUID,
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

    old_snapshot = {
        field: getattr(existing, field)
        for field in ("title", "description", "status", "priority", "assignee_id", "due_date")
    }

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

    diff: dict[str, Any] = {}
    for field, old_val in old_snapshot.items():
        if field in fields_set:
            new_val = getattr(updated, field)
            s_old = serialize_diff_value(old_val)
            s_new = serialize_diff_value(new_val)
            if s_old != s_new:
                diff[field] = [s_old, s_new]

    db.add(
        ActivityLog(
            project_id=project_id,
            actor_id=actor_id,
            entity_type="task",
            entity_id=updated.id,
            action="task.updated",
            meta=diff,
        )
    )
    await db.commit()
    await db.refresh(updated)
    return updated


async def move_task(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    task_id: uuid.UUID,
    actor_id: uuid.UUID | None = None,
    expected_version: int,
    target_status: TaskStatus,
    prev_task_id: uuid.UUID | None,
    next_task_id: uuid.UUID | None,
) -> tuple[Task, bool]:
    """Move a task to a target status and fractional position, renormalizing small gaps.

    Returns (updated_task, renormalized).
    """
    if prev_task_id == task_id or next_task_id == task_id:
        raise ProblemDetailError(
            status_code=422,
            title="Invalid task move",
            detail="A task cannot be positioned relative to itself.",
            error_type="https://teamflow.dev/problems/invalid-move",
        )
    if prev_task_id is not None and prev_task_id == next_task_id:
        raise ProblemDetailError(
            status_code=422,
            title="Invalid task move",
            detail="prev_task_id and next_task_id must be distinct.",
            error_type="https://teamflow.dev/problems/invalid-move",
        )

    existing = await get_task_or_404(db, project_id=project_id, task_id=task_id)
    if existing.version != expected_version:
        _raise_version_conflict(existing)
    old_status = existing.status
    old_position = existing.position

    column_tasks = list(
        (
            await db.execute(
                select(Task)
                .where(
                    Task.project_id == project_id,
                    Task.status == target_status,
                    Task.id != task_id,
                )
                .order_by(Task.position.asc(), Task.id.asc())
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )

    id_to_idx = {t.id: idx for idx, t in enumerate(column_tasks)}
    if prev_task_id is not None and prev_task_id not in id_to_idx:
        raise ProblemDetailError(
            status_code=422,
            title="Invalid task move",
            detail="prev_task_id is not in the target status column.",
            error_type="https://teamflow.dev/problems/invalid-move",
        )
    if next_task_id is not None and next_task_id not in id_to_idx:
        raise ProblemDetailError(
            status_code=422,
            title="Invalid task move",
            detail="next_task_id is not in the target status column.",
            error_type="https://teamflow.dev/problems/invalid-move",
        )

    if prev_task_id is not None and next_task_id is not None:
        prev_idx = id_to_idx[prev_task_id]
        next_idx = id_to_idx[next_task_id]
        if prev_idx >= next_idx:
            raise ProblemDetailError(
                status_code=422,
                title="Invalid task move",
                detail="prev_task_id must appear before next_task_id in the column.",
                error_type="https://teamflow.dev/problems/invalid-move",
            )
        insert_idx = prev_idx + 1
    elif prev_task_id is not None:
        insert_idx = id_to_idx[prev_task_id] + 1
    elif next_task_id is not None:
        insert_idx = id_to_idx[next_task_id]
    else:
        insert_idx = len(column_tasks)

    left = column_tasks[insert_idx - 1] if insert_idx > 0 else None
    right = column_tasks[insert_idx] if insert_idx < len(column_tasks) else None

    needs_renorm = False
    if left is None and right is None:
        new_position = POSITION_STEP
    elif left is None and right is not None:
        new_position = right.position - POSITION_STEP
    elif left is not None and right is None:
        new_position = left.position + POSITION_STEP
    else:
        assert left is not None and right is not None
        gap = right.position - left.position
        if gap <= MIN_POSITION_GAP:
            needs_renorm = True
            new_position = Decimal(insert_idx + 1) * POSITION_STEP
        else:
            new_position = (left.position + right.position) / Decimal(2)

    now = datetime.now(UTC)
    updated = (
        await db.execute(
            update(Task)
            .where(
                Task.id == task_id,
                Task.project_id == project_id,
                Task.version == expected_version,
            )
            .values(
                status=target_status,
                position=new_position,
                version=Task.version + 1,
                updated_at=now,
            )
            .returning(Task)
        )
    ).scalar_one_or_none()

    if updated is None:
        await db.rollback()
        current = await get_task_or_404(db, project_id=project_id, task_id=task_id)
        _raise_version_conflict(current)

    if needs_renorm:
        ordered_siblings: list[Task | None] = [
            *column_tasks[:insert_idx],
            None,
            *column_tasks[insert_idx:],
        ]
        for idx, sibling in enumerate(ordered_siblings, start=1):
            if sibling is None:
                continue
            target_pos = Decimal(idx) * POSITION_STEP
            if sibling.position != target_pos:
                await db.execute(
                    update(Task).where(Task.id == sibling.id).values(position=target_pos)
                )

    move_meta: dict[str, Any] = {"position": [str(old_position), str(updated.position)]}
    if old_status != target_status:
        move_meta["status"] = [old_status.value, target_status.value]
    db.add(
        ActivityLog(
            project_id=project_id,
            actor_id=actor_id,
            entity_type="task",
            entity_id=updated.id,
            action="task.moved",
            meta=move_meta,
        )
    )
    await db.commit()
    await db.refresh(updated)
    return updated, needs_renorm


async def delete_task(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    task_id: uuid.UUID,
    actor_id: uuid.UUID,
) -> None:
    """Delete a task inside the given project and log the deletion."""
    task = await get_task_or_404(db, project_id=project_id, task_id=task_id)
    title = task.title
    await db.delete(task)
    db.add(
        ActivityLog(
            project_id=project_id,
            actor_id=actor_id,
            entity_type="task",
            entity_id=task_id,
            action="task.deleted",
            meta={"title": title},
        )
    )
    await db.commit()


def to_task_response(task: Task) -> TaskResponse:
    """Convert a Task ORM model to its API response schema."""
    return TaskResponse.model_validate(task)
