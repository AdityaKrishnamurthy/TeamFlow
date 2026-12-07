from datetime import UTC, datetime, timedelta

from app.core.config import Settings
from app.db.session import create_session_factory
from app.models.enums import OutboxStatus
from app.models.outbox import OutboxEvent
from app.outbox import emit
from app.services.outbox_relay import relay_once
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.test_tasks import _setup_project_users


async def test_outbox_events_emitted_in_same_transaction_and_absent_on_rollback(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    project_id, users = await _setup_project_users(
        client, db_session, test_settings, prefix="outbox1"
    )
    owner_token = users["owner"][1]
    member_user, member_token = users["member"]
    outsider_user = users["outsider"][0]
    member_id = str(member_user.id)
    outsider_id = str(outsider_user.id)

    # 1. Invitation emits invitation.created
    inv_resp = await client.post(
        f"/projects/{project_id}/invitations",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"email": "new-outbox@example.com", "role": "member"},
    )
    assert inv_resp.status_code == 201

    # 2. Task creation with assignee emits task.assigned + board.changed(task.created)
    task_resp = await client.post(
        f"/projects/{project_id}/tasks",
        headers={"Authorization": f"Bearer {member_token}"},
        json={"title": "Wire outbox", "assignee_id": member_id},
    )
    assert task_resp.status_code == 201
    task_id = task_resp.json()["id"]

    # 3. Comment creation emits comment.created + board.changed(comment.created)
    cmt_resp = await client.post(
        f"/tasks/{task_id}/comments",
        headers={"Authorization": f"Bearer {member_token}"},
        json={"body": "Outbox comment"},
    )
    assert cmt_resp.status_code == 201

    events = (
        (
            await db_session.execute(
                select(OutboxEvent).order_by(OutboxEvent.created_at.asc(), OutboxEvent.id.asc())
            )
        )
        .scalars()
        .all()
    )
    event_types = [e.event_type for e in events]
    assert "invitation.created" in event_types
    assert "task.assigned" in event_types
    assert "comment.created" in event_types
    assert any(
        e.event_type == "board.changed" and e.payload["type"] == "task.created" for e in events
    )
    assert any(
        e.event_type == "board.changed" and e.payload["type"] == "comment.created" for e in events
    )

    count_before = (
        await db_session.execute(select(func.count()).select_from(OutboxEvent))
    ).scalar_one()

    # Failed 422 assignee update and 409 version conflict must leave zero new outbox rows.
    assert (
        await client.patch(
            f"/projects/{project_id}/tasks/{task_id}",
            headers={"Authorization": f"Bearer {member_token}", "If-Match": '"1"'},
            json={"assignee_id": outsider_id},
        )
    ).status_code == 422
    assert (
        await client.patch(
            f"/projects/{project_id}/tasks/{task_id}",
            headers={"Authorization": f"Bearer {member_token}", "If-Match": '"99"'},
            json={"title": "Should conflict"},
        )
    ).status_code == 409

    count_after = (
        await db_session.execute(select(func.count()).select_from(OutboxEvent))
    ).scalar_one()
    assert count_after == count_before


async def test_relay_once_claims_due_events_and_is_idempotent(
    db_engine: AsyncEngine,
    redis_client: Redis,
) -> None:
    session_factory = create_session_factory(db_engine)
    created_ids = []
    now = datetime.now(UTC)

    try:
        async with session_factory() as db:
            due_evt = emit(db, "test.due", {"n": 1}, available_at=now - timedelta(seconds=1))
            future_evt = emit(db, "test.due", {"n": 2}, available_at=now + timedelta(minutes=5))
            await db.commit()
            created_ids = [due_evt.id, future_evt.id]

        calls: list[str] = []

        async def handle_due(event: OutboxEvent, *, redis: Redis) -> None:
            _ = redis
            calls.append(str(event.id))

        processed = await relay_once(
            session_factory,
            handlers={"test.due": handle_due},
            redis=redis_client,
            now_fn=lambda: now,
        )
        assert processed == 1
        assert calls == [str(created_ids[0])]

        async with session_factory() as db:
            due_row = (
                await db.execute(select(OutboxEvent).where(OutboxEvent.id == created_ids[0]))
            ).scalar_one()
            future_row = (
                await db.execute(select(OutboxEvent).where(OutboxEvent.id == created_ids[1]))
            ).scalar_one()
            assert due_row.status == OutboxStatus.DONE
            assert future_row.status == OutboxStatus.PENDING

            # Simulate DB crash before marking done: reset status back to pending and relay again.
            due_row.status = OutboxStatus.PENDING
            await db.commit()

        await relay_once(
            session_factory,
            handlers={"test.due": handle_due},
            redis=redis_client,
            now_fn=lambda: now,
        )
        # Handler was NOT executed a second time because Redis idempotency key existed.
        assert calls == [str(created_ids[0])]
    finally:
        if created_ids:
            async with session_factory() as cleanup:
                await cleanup.execute(delete(OutboxEvent).where(OutboxEvent.id.in_(created_ids)))
                await cleanup.commit()
