import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from app.models import (
    ActivityLog,
    Comment,
    IdempotencyKey,
    Invitation,
    OutboxEvent,
    OutboxStatus,
    Project,
    ProjectMember,
    ProjectRole,
    RefreshToken,
    Task,
    TaskPriority,
    TaskStatus,
    User,
)
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession


async def test_schema_round_trip_across_all_tables(db_session: AsyncSession) -> None:
    now = datetime.now(UTC)
    owner = User(
        email="owner@example.com",
        name="Aditya",
        password_hash="$argon2id$placeholder",
    )
    member = User(
        email="member@example.com",
        name="Abhiram",
        password_hash="$argon2id$placeholder",
    )
    db_session.add_all([owner, member])
    await db_session.flush()

    refresh = RefreshToken(
        user_id=owner.id,
        token_hash="a" * 64,
        family_id=uuid.uuid4(),
        expires_at=now + timedelta(days=7),
    )
    project = Project(
        name="Study Assistant",
        description="Capstone tracker",
        owner_id=owner.id,
    )
    db_session.add_all([refresh, project])
    await db_session.flush()

    membership = ProjectMember(project_id=project.id, user_id=owner.id, role=ProjectRole.OWNER)
    invite = Invitation(
        project_id=project.id,
        email="invitee@example.com",
        role=ProjectRole.MEMBER,
        token_hash="b" * 64,
        invited_by=owner.id,
        expires_at=now + timedelta(days=7),
    )
    task = Task(
        project_id=project.id,
        title="Build schema",
        description="Create Alembic migrations",
        status=TaskStatus.IN_PROGRESS,
        priority=TaskPriority.HIGH,
        assignee_id=member.id,
        position=Decimal("1000"),
        created_by=owner.id,
    )
    db_session.add_all([membership, invite, task])
    await db_session.flush()

    comment = Comment(task_id=task.id, author_id=member.id, body="Looks clean")
    activity = ActivityLog(
        project_id=project.id,
        actor_id=owner.id,
        entity_type="task",
        entity_id=task.id,
        action="created",
        meta={"title": "Build schema"},
    )
    outbox = OutboxEvent(
        event_type="task.assigned",
        payload={"task_id": str(task.id)},
        status=OutboxStatus.PENDING,
    )
    idempotency = IdempotencyKey(
        user_id=owner.id,
        key="req-123",
        request_hash="c" * 64,
        response_status=201,
        response_body={"id": str(task.id)},
        expires_at=now + timedelta(hours=24),
    )
    db_session.add_all([comment, activity, outbox, idempotency])
    await db_session.flush()

    loaded_task = (await db_session.execute(select(Task).where(Task.id == task.id))).scalar_one()
    assert loaded_task.version == 1
    assert loaded_task.status == TaskStatus.IN_PROGRESS
    assert loaded_task.priority == TaskPriority.HIGH


async def test_deleting_project_cascades_to_tasks_and_comments(db_session: AsyncSession) -> None:
    owner = User(email="cascade-owner@example.com", name="Owner", password_hash="hash")
    db_session.add(owner)
    await db_session.flush()

    project = Project(name="Cascade Project", owner_id=owner.id)
    db_session.add(project)
    await db_session.flush()

    task = Task(project_id=project.id, title="Task 1", position=Decimal("1000"))
    db_session.add(task)
    await db_session.flush()

    comment = Comment(task_id=task.id, author_id=owner.id, body="Comment 1")
    db_session.add(comment)
    await db_session.flush()

    await db_session.delete(project)
    await db_session.flush()

    assert (
        await db_session.execute(select(Task).where(Task.id == task.id))
    ).scalar_one_or_none() is None
    assert (
        await db_session.execute(select(Comment).where(Comment.id == comment.id))
    ).scalar_one_or_none() is None


async def test_deleting_assignee_sets_task_assignee_null(db_session: AsyncSession) -> None:
    owner = User(email="owner2@example.com", name="Owner", password_hash="hash")
    assignee = User(email="assignee@example.com", name="Assignee", password_hash="hash")
    db_session.add_all([owner, assignee])
    await db_session.flush()

    project = Project(name="Set Null Project", owner_id=owner.id)
    db_session.add(project)
    await db_session.flush()

    task = Task(
        project_id=project.id,
        title="Assigned Task",
        assignee_id=assignee.id,
        position=Decimal("1000"),
    )
    db_session.add(task)
    await db_session.flush()

    task_id = task.id
    await db_session.delete(assignee)
    await db_session.flush()
    db_session.expire_all()

    reloaded = (await db_session.execute(select(Task).where(Task.id == task_id))).scalar_one()
    assert reloaded.assignee_id is None


async def test_duplicate_membership_fails_at_database_level(db_session: AsyncSession) -> None:
    user = User(email="dup-member@example.com", name="Member", password_hash="hash")
    db_session.add(user)
    await db_session.flush()

    project = Project(name="Membership Uniq", owner_id=user.id)
    db_session.add(project)
    await db_session.flush()

    db_session.add(ProjectMember(project_id=project.id, user_id=user.id, role=ProjectRole.OWNER))
    await db_session.flush()

    async with db_session.begin_nested():
        db_session.add(
            ProjectMember(project_id=project.id, user_id=user.id, role=ProjectRole.ADMIN)
        )
        with pytest.raises(IntegrityError):
            await db_session.flush()


async def test_duplicate_pending_invite_fails_but_reinvite_after_accept_succeeds(
    db_session: AsyncSession,
) -> None:
    owner = User(email="invite-owner@example.com", name="Owner", password_hash="hash")
    db_session.add(owner)
    await db_session.flush()

    project = Project(name="Invite Uniq", owner_id=owner.id)
    db_session.add(project)
    await db_session.flush()

    now = datetime.now(UTC)
    first = Invitation(
        project_id=project.id,
        email="NewUser@Example.com",
        role=ProjectRole.MEMBER,
        token_hash="1" * 64,
        invited_by=owner.id,
        expires_at=now + timedelta(days=7),
    )
    db_session.add(first)
    await db_session.flush()

    async with db_session.begin_nested():
        db_session.add(
            Invitation(
                project_id=project.id,
                email="newuser@example.com",
                role=ProjectRole.ADMIN,
                token_hash="2" * 64,
                invited_by=owner.id,
                expires_at=now + timedelta(days=7),
            )
        )
        with pytest.raises(IntegrityError):
            await db_session.flush()

    first.accepted_at = now
    await db_session.flush()

    second = Invitation(
        project_id=project.id,
        email="newuser@example.com",
        role=ProjectRole.MEMBER,
        token_hash="3" * 64,
        invited_by=owner.id,
        expires_at=now + timedelta(days=7),
    )
    db_session.add(second)
    await db_session.flush()


async def test_duplicate_case_insensitive_user_email_fails(db_session: AsyncSession) -> None:
    db_session.add(User(email="CaseTest@Example.com", name="First", password_hash="hash"))
    await db_session.flush()

    async with db_session.begin_nested():
        db_session.add(User(email="casetest@example.com", name="Second", password_hash="hash"))
        with pytest.raises(IntegrityError):
            await db_session.flush()


async def test_duplicate_idempotency_key_fails_at_database_level(
    db_session: AsyncSession,
) -> None:
    user = User(email="idem@example.com", name="Idem", password_hash="hash")
    db_session.add(user)
    await db_session.flush()

    expires = datetime.now(UTC) + timedelta(hours=24)
    db_session.add(
        IdempotencyKey(
            user_id=user.id,
            key="create-task-1",
            request_hash="d" * 64,
            expires_at=expires,
        )
    )
    await db_session.flush()

    async with db_session.begin_nested():
        db_session.add(
            IdempotencyKey(
                user_id=user.id,
                key="create-task-1",
                request_hash="d" * 64,
                expires_at=expires,
            )
        )
        with pytest.raises(IntegrityError):
            await db_session.flush()
