import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, NoReturn

from sqlalchemy import Numeric, case, cast, func, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import ProblemDetailError
from app.core.pagination import decode_cursor, encode_cursor
from app.models.activity import ActivityLog
from app.models.enums import TaskPriority, TaskStatus
from app.models.project import Project, ProjectMember
from app.models.task import Comment, Task
from app.models.user import User
from app.outbox import emit
from app.schemas.tasks import TaskAssigneeSummary, TaskResponse
from app.services.activity import serialize_diff_value

POSITION_STEP = Decimal("1000")
MIN_POSITION_GAP = Decimal("0.000001")
FAR_FUTURE_DT = datetime(9999, 12, 31, 23, 59, 59, tzinfo=UTC)

PRIORITY_RANK_EXPR = case(
    (Task.priority == TaskPriority.URGENT, 4),
    (Task.priority == TaskPriority.HIGH, 3),
    (Task.priority == TaskPriority.MEDIUM, 2),
    else_=1,
)
PRIORITY_RANK_MAP: dict[TaskPriority, int] = {
    TaskPriority.LOW: 1,
    TaskPriority.MEDIUM: 2,
    TaskPriority.HIGH: 3,
    TaskPriority.URGENT: 4,
}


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
    if assignee_id is not None:
        assignee_row = (
            await db.execute(select(User.email, User.name).where(User.id == assignee_id))
        ).one_or_none()
        proj_name = (
            await db.execute(select(Project.name).where(Project.id == project_id))
        ).scalar_one()
        if assignee_row is not None:
            emit(
                db,
                "task.assigned",
                {
                    "task_id": str(task.id),
                    "project_id": str(project_id),
                    "project_name": proj_name,
                    "title": task.title,
                    "assignee_id": str(assignee_id),
                    "assignee_email": assignee_row[0],
                    "assignee_name": assignee_row[1],
                    "actor_id": str(creator_id),
                },
            )
    await db.flush()
    reloaded = await get_task_or_404(db, project_id=project_id, task_id=task.id)
    hydrated_resp = (await hydrate_task_responses(db, [reloaded]))[0]
    emit(
        db,
        "board.changed",
        {
            "project_id": str(project_id),
            "type": "task.created",
            "version": reloaded.version,
            "actor_id": str(creator_id),
            "data": hydrated_resp.model_dump(mode="json"),
        },
    )
    await db.commit()
    return reloaded


async def hydrate_task_responses(
    db: AsyncSession,
    tasks: list[Task],
) -> list[TaskResponse]:
    """Hydrate comment counts in a single batched query alongside selectinloaded assignees."""
    if not tasks:
        return []

    task_ids = [t.id for t in tasks]
    rows = (
        await db.execute(
            select(Comment.task_id, func.count())
            .where(Comment.task_id.in_(task_ids))
            .group_by(Comment.task_id)
        )
    ).all()
    counts: dict[uuid.UUID, int] = {tid: int(cnt) for tid, cnt in rows}

    return [
        TaskResponse(
            id=t.id,
            project_id=t.project_id,
            title=t.title,
            description=t.description,
            status=t.status,
            priority=t.priority,
            assignee_id=t.assignee_id,
            assignee=(
                TaskAssigneeSummary.model_validate(t.assignee) if t.assignee is not None else None
            ),
            comment_count=counts.get(t.id, 0),
            due_date=t.due_date,
            position=t.position,
            version=t.version,
            created_by=t.created_by,
            created_at=t.created_at,
            updated_at=t.updated_at,
        )
        for t in tasks
    ]


def _invalid_cursor_error() -> ProblemDetailError:
    return ProblemDetailError(
        status_code=400,
        title="Invalid cursor",
        detail="Pagination cursor is malformed.",
        error_type="https://teamflow.dev/problems/invalid-cursor",
    )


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
) -> tuple[list[TaskResponse], str | None]:
    """List tasks with Postgres full-text search, filters, keyset cursors, and no N+1."""
    cleaned_q = q.strip() if q is not None else ""
    effective_sort = sort or ("relevance" if cleaned_q else "position")
    if effective_sort == "relevance" and not cleaned_q:
        effective_sort = "position"

    cursor_data = decode_cursor(cursor, expected_sort=effective_sort) if cursor else None

    tsquery = func.websearch_to_tsquery("english", cleaned_q) if cleaned_q else None
    rank_expr = (
        cast(func.ts_rank(Task.search_vector, tsquery), Numeric(12, 6))
        if tsquery is not None
        else None
    )

    stmt = select(Task).options(selectinload(Task.assignee)).where(Task.project_id == project_id)
    if tsquery is not None:
        stmt = stmt.where(Task.search_vector.op("@@")(tsquery))
    if status is not None:
        stmt = stmt.where(Task.status == status)
    if assignee_id is not None:
        stmt = stmt.where(Task.assignee_id == assignee_id)
    if priority is not None:
        stmt = stmt.where(Task.priority == priority)

    if cursor_data is not None:
        try:
            cursor_id = uuid.UUID(str(cursor_data["id"]))
            if effective_sort == "relevance" and rank_expr is not None:
                cursor_rank = Decimal(str(cursor_data["v"]))
                stmt = stmt.where(tuple_(rank_expr, Task.id) < (cursor_rank, cursor_id))
            elif effective_sort == "created_at":
                cursor_dt = datetime.fromisoformat(str(cursor_data["v"]))
                stmt = stmt.where(tuple_(Task.created_at, Task.id) < (cursor_dt, cursor_id))
            elif effective_sort == "due_date":
                cursor_is_null = bool(cursor_data["n"])
                cursor_due = (
                    FAR_FUTURE_DT
                    if cursor_is_null
                    else datetime.fromisoformat(str(cursor_data["v"]))
                )
                stmt = stmt.where(
                    tuple_(
                        Task.due_date.is_(None),
                        func.coalesce(Task.due_date, FAR_FUTURE_DT),
                        Task.id,
                    )
                    > (cursor_is_null, cursor_due, cursor_id)
                )
            elif effective_sort == "priority":
                cursor_rank_int = int(cursor_data["r"])
                cursor_pos = Decimal(str(cursor_data["p"]))
                stmt = stmt.where(
                    tuple_(PRIORITY_RANK_EXPR, -Task.position, Task.id)
                    < (cursor_rank_int, -cursor_pos, cursor_id)
                )
            else:
                cursor_pos = Decimal(str(cursor_data["v"]))
                stmt = stmt.where(tuple_(Task.position, Task.id) > (cursor_pos, cursor_id))
        except (KeyError, ValueError, ArithmeticError) as exc:
            raise _invalid_cursor_error() from exc

    if effective_sort == "relevance" and rank_expr is not None:
        stmt = stmt.order_by(rank_expr.desc(), Task.id.desc())
    elif effective_sort == "created_at":
        stmt = stmt.order_by(Task.created_at.desc(), Task.id.desc())
    elif effective_sort == "due_date":
        stmt = stmt.order_by(
            Task.due_date.is_(None).asc(),
            func.coalesce(Task.due_date, FAR_FUTURE_DT).asc(),
            Task.id.asc(),
        )
    elif effective_sort == "priority":
        stmt = stmt.order_by(PRIORITY_RANK_EXPR.desc(), Task.position.asc(), Task.id.asc())
    else:
        stmt = stmt.order_by(Task.position.asc(), Task.id.asc())

    stmt = stmt.limit(limit + 1)

    if effective_sort == "relevance" and rank_expr is not None:
        raw_rows = (await db.execute(stmt.add_columns(rank_expr.label("search_rank")))).all()
        has_more = len(raw_rows) > limit
        page_rows = raw_rows[:limit]
        items = [row._tuple()[0] for row in page_rows]
        next_cursor = None
        if has_more and page_rows:
            last_row = page_rows[-1]
            last_task_obj: Task = last_row[0]
            last_rank: Decimal = last_row[1]
            next_cursor = encode_cursor(
                {"sort": effective_sort, "v": str(last_rank), "id": str(last_task_obj.id)}
            )
    else:
        raw_tasks = list((await db.execute(stmt)).scalars().all())
        has_more = len(raw_tasks) > limit
        items = raw_tasks[:limit]
        next_cursor = None
        if has_more and items:
            last_task = items[-1]
            if effective_sort == "created_at":
                cursor_payload: dict[str, Any] = {
                    "sort": effective_sort,
                    "v": last_task.created_at.isoformat(),
                    "id": str(last_task.id),
                }
            elif effective_sort == "due_date":
                cursor_payload = {
                    "sort": effective_sort,
                    "n": last_task.due_date is None,
                    "v": last_task.due_date.isoformat() if last_task.due_date else None,
                    "id": str(last_task.id),
                }
            elif effective_sort == "priority":
                cursor_payload = {
                    "sort": effective_sort,
                    "r": PRIORITY_RANK_MAP[last_task.priority],
                    "p": str(last_task.position),
                    "id": str(last_task.id),
                }
            else:
                cursor_payload = {
                    "sort": effective_sort,
                    "v": str(last_task.position),
                    "id": str(last_task.id),
                }
            next_cursor = encode_cursor(cursor_payload)

    hydrated = await hydrate_task_responses(db, items)
    return hydrated, next_cursor


async def get_task_or_404(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    task_id: uuid.UUID,
) -> Task:
    """Load a task within a project (with assignee) or raise 404."""
    task = (
        await db.execute(
            select(Task)
            .options(selectinload(Task.assignee))
            .where(Task.id == task_id, Task.project_id == project_id)
        )
    ).scalar_one_or_none()
    if task is None:
        raise ProblemDetailError(
            status_code=404,
            title="Task not found",
            detail="Task not found.",
            error_type="https://teamflow.dev/problems/task-not-found",
        )
    return task


def _raise_version_conflict(current_task: Task, current_response: TaskResponse) -> NoReturn:
    raise ProblemDetailError(
        status_code=409,
        title="Task version conflict",
        detail=(
            f"Task was updated concurrently (current version is {current_task.version}). "
            "Refresh and retry."
        ),
        error_type="https://teamflow.dev/problems/version-conflict",
        headers={"ETag": format_etag(current_task.version)},
        extra={"current": current_response.model_dump(mode="json")},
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
        hydrated = (await hydrate_task_responses(db, [current]))[0]
        _raise_version_conflict(current, hydrated)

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
    if (
        "assignee_id" in fields_set
        and updated.assignee_id is not None
        and updated.assignee_id != old_snapshot["assignee_id"]
    ):
        assignee_row = (
            await db.execute(select(User.email, User.name).where(User.id == updated.assignee_id))
        ).one_or_none()
        proj_name = (
            await db.execute(select(Project.name).where(Project.id == project_id))
        ).scalar_one()
        if assignee_row is not None:
            emit(
                db,
                "task.assigned",
                {
                    "task_id": str(updated.id),
                    "project_id": str(project_id),
                    "project_name": proj_name,
                    "title": updated.title,
                    "assignee_id": str(updated.assignee_id),
                    "assignee_email": assignee_row[0],
                    "assignee_name": assignee_row[1],
                    "actor_id": str(actor_id),
                },
            )
    reloaded = await get_task_or_404(db, project_id=project_id, task_id=updated.id)
    hydrated_resp = (await hydrate_task_responses(db, [reloaded]))[0]
    emit(
        db,
        "board.changed",
        {
            "project_id": str(project_id),
            "type": "task.updated",
            "version": reloaded.version,
            "actor_id": str(actor_id),
            "data": hydrated_resp.model_dump(mode="json"),
        },
    )
    await db.commit()
    return reloaded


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
    """Move a task to a target status and fractional position, renormalizing small gaps."""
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
        hydrated = (await hydrate_task_responses(db, [existing]))[0]
        _raise_version_conflict(existing, hydrated)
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
        hydrated = (await hydrate_task_responses(db, [current]))[0]
        _raise_version_conflict(current, hydrated)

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
    reloaded = await get_task_or_404(db, project_id=project_id, task_id=updated.id)
    hydrated_resp = (await hydrate_task_responses(db, [reloaded]))[0]
    emit(
        db,
        "board.changed",
        {
            "project_id": str(project_id),
            "type": "task.moved",
            "version": reloaded.version,
            "actor_id": str(actor_id) if actor_id else None,
            "data": hydrated_resp.model_dump(mode="json"),
        },
    )
    await db.commit()
    return reloaded, needs_renorm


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
    task_status = task.status.value
    task_version = task.version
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
    emit(
        db,
        "board.changed",
        {
            "project_id": str(project_id),
            "type": "task.deleted",
            "version": task_version,
            "actor_id": str(actor_id),
            "data": {"id": str(task_id), "project_id": str(project_id), "status": task_status},
        },
    )
    await db.commit()


async def to_single_task_response(db: AsyncSession, task: Task) -> TaskResponse:
    """Hydrate a single Task ORM model into a TaskResponse."""
    return (await hydrate_task_responses(db, [task]))[0]
