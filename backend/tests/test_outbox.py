import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from app.auth.passwords import hash_password
from app.auth.tokens import create_access_token
from app.core.config import Settings
from app.db.session import create_session_factory
from app.models.enums import OutboxStatus
from app.models.outbox import OutboxEvent
from app.models.user import User
from app.outbox import emit
from app.services.outbox_handlers import build_outbox_handlers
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


async def test_always_failing_handler_backs_off_and_dead_letters_after_8_attempts(
    db_engine: AsyncEngine,
    redis_client: Redis,
) -> None:
    session_factory = create_session_factory(db_engine)
    event_id = None
    fake_now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)

    try:
        async with session_factory() as db:
            evt = emit(db, "test.fail", {"x": 1}, available_at=fake_now)
            await db.commit()
            event_id = evt.id

        async def always_fail(event: OutboxEvent, *, redis: Redis) -> None:
            _ = event, redis
            raise RuntimeError("SMTP connection timed out")

        expected_backoffs = [2, 4, 8, 16, 32, 64, 128]
        for attempt_idx in range(8):
            count = await relay_once(
                session_factory,
                handlers={"test.fail": always_fail},
                redis=redis_client,
                now_fn=lambda ts=fake_now: ts,
                jitter_fn=lambda _: 0.0,
            )
            assert count == 1

            async with session_factory() as db:
                row = (
                    await db.execute(select(OutboxEvent).where(OutboxEvent.id == event_id))
                ).scalar_one()
                assert row.attempts == attempt_idx + 1
                assert row.last_error == "RuntimeError: SMTP connection timed out"

                if attempt_idx < 7:
                    assert row.status == OutboxStatus.PENDING
                    delay = expected_backoffs[attempt_idx]
                    assert row.next_attempt_at == fake_now + timedelta(seconds=delay)
                    # Attempting before backoff expires must claim zero rows.
                    early = await relay_once(
                        session_factory,
                        handlers={"test.fail": always_fail},
                        redis=redis_client,
                        now_fn=lambda ts=fake_now, d=delay: ts + timedelta(seconds=d - 1),
                    )
                    assert early == 0
                    fake_now = row.next_attempt_at
                else:
                    assert row.status == OutboxStatus.DEAD
    finally:
        if event_id is not None:
            async with session_factory() as cleanup:
                await cleanup.execute(delete(OutboxEvent).where(OutboxEvent.id == event_id))
                await cleanup.commit()


async def test_admin_outbox_endpoints_require_admin_email_and_retry_dead_event(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    admin_user = User(
        email="admin@example.com",
        name="Ops Admin",
        password_hash=hash_password("strong-password-123"),
    )
    regular_user = User(
        email="regular@example.com",
        name="Regular User",
        password_hash=hash_password("strong-password-123"),
    )
    db_session.add_all([admin_user, regular_user])
    await db_session.flush()

    dead_evt = OutboxEvent(
        event_type="invitation.created",
        payload={"email": "invitee@example.com"},
        status=OutboxStatus.DEAD,
        attempts=8,
        last_error="SMTP 550",
    )
    db_session.add(dead_evt)
    await db_session.commit()

    admin_token, _ = create_access_token(admin_user.id, test_settings)
    regular_token, _ = create_access_token(regular_user.id, test_settings)

    assert (
        await client.get(
            "/admin/outbox?status=dead",
            headers={"Authorization": f"Bearer {regular_token}"},
        )
    ).status_code == 403

    listed = await client.get(
        "/admin/outbox?status=dead",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert listed.status_code == 200
    assert any(item["id"] == str(dead_evt.id) for item in listed.json())

    retried = await client.post(
        f"/admin/outbox/{dead_evt.id}/retry",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert retried.status_code == 200
    assert retried.json()["status"] == "pending"
    assert retried.json()["attempts"] == 0
    assert retried.json()["last_error"] is None


async def test_email_and_board_changed_handlers_dispatch_properly(
    db_engine: AsyncEngine,
    redis_client: Redis,
    test_settings: Settings,
) -> None:
    session_factory = create_session_factory(db_engine)
    created_ids = []
    sent_messages: list[tuple[str, str, str, str]] = []

    def fake_smtp(
        *,
        host: str,
        port: int,
        sender: str,
        recipient: str,
        subject: str,
        text_body: str,
        html_body: str,
    ) -> None:
        _ = host, port, sender
        sent_messages.append((recipient, subject, text_body, html_body))

    pubsub = redis_client.pubsub()
    await pubsub.subscribe("project:11111111-1111-1111-1111-111111111111")
    await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.5)

    try:
        async with session_factory() as db:
            e1 = emit(
                db,
                "invitation.created",
                {
                    "project_id": "11111111-1111-1111-1111-111111111111",
                    "project_name": "Study <Assistant>",
                    "inviter_name": "Aditya",
                    "role": "member",
                    "email": "abhiram@example.com",
                    "accept_url": "http://localhost:3000/invite/secret123",
                },
            )
            e2 = emit(
                db,
                "task.assigned",
                {
                    "project_id": "11111111-1111-1111-1111-111111111111",
                    "task_id": "22222222-2222-2222-2222-222222222222",
                    "project_name": "Study Assistant",
                    "title": "Build outbox",
                    "assignee_name": "Abhiram",
                    "assignee_email": "abhiram@example.com",
                },
            )
            e3 = emit(
                db,
                "board.changed",
                {
                    "project_id": "11111111-1111-1111-1111-111111111111",
                    "type": "task.created",
                    "version": 1,
                    "actor_id": "33333333-3333-3333-3333-333333333333",
                    "data": {"id": "22222222-2222-2222-2222-222222222222"},
                },
            )
            await db.commit()
            created_ids = [e1.id, e2.id, e3.id]

        handlers = build_outbox_handlers(test_settings)
        with patch("app.services.email._send_smtp_sync", side_effect=fake_smtp):
            processed = await relay_once(
                session_factory,
                handlers=handlers,
                redis=redis_client,
            )
        assert processed == 3
        assert len(sent_messages) == 2
        by_subject = {m[1]: m for m in sent_messages}
        invite_msg = by_subject["You're invited to join Study <Assistant> on TeamFlow"]
        assign_msg = by_subject["[Study Assistant] Task assigned: Build outbox"]
        assert invite_msg[0] == "abhiram@example.com"
        assert "Study &lt;Assistant&gt;" in invite_msg[3]
        assert "secret123" in invite_msg[2]
        assert assign_msg[0] == "abhiram@example.com"

        msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=2.0)
        assert msg is not None
        assert '"type": "task.created"' in msg["data"]
    finally:
        await pubsub.unsubscribe("project:11111111-1111-1111-1111-111111111111")
        await pubsub.aclose()
        if created_ids:
            async with session_factory() as cleanup:
                await cleanup.execute(delete(OutboxEvent).where(OutboxEvent.id.in_(created_ids)))
                await cleanup.commit()


async def test_two_concurrent_workers_process_each_event_exactly_once(
    db_engine: AsyncEngine,
    redis_client: Redis,
) -> None:
    session_factory = create_session_factory(db_engine)
    created_ids = []
    handled_ids: list[str] = []

    try:
        async with session_factory() as db:
            events = [emit(db, "test.conc", {"i": i}) for i in range(12)]
            await db.commit()
            created_ids = [evt.id for evt in events]

        async def handle_conc(event: OutboxEvent, *, redis: Redis) -> None:
            _ = redis
            await asyncio.sleep(0.02)
            handled_ids.append(str(event.id))

        counts = await asyncio.gather(
            relay_once(
                session_factory,
                handlers={"test.conc": handle_conc},
                redis=redis_client,
                batch_size=6,
            ),
            relay_once(
                session_factory,
                handlers={"test.conc": handle_conc},
                redis=redis_client,
                batch_size=6,
            ),
        )
        assert sum(counts) == 12
        assert len(handled_ids) == 12
        assert set(handled_ids) == {str(eid) for eid in created_ids}

        async with session_factory() as verify_db:
            statuses = (
                (
                    await verify_db.execute(
                        select(OutboxEvent.status).where(OutboxEvent.id.in_(created_ids))
                    )
                )
                .scalars()
                .all()
            )
            assert statuses == [OutboxStatus.DONE] * 12
    finally:
        if created_ids:
            async with session_factory() as cleanup:
                await cleanup.execute(delete(OutboxEvent).where(OutboxEvent.id.in_(created_ids)))
                await cleanup.commit()


async def test_worker_lifecycle_startup_relay_and_shutdown(
    postgres_url: str,
    redis_url: str,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.worker import relay_outbox_job, shutdown, startup

    monkeypatch.setattr(
        "app.worker.get_settings",
        lambda: test_settings.model_copy(
            update={"database_url": postgres_url, "redis_url": redis_url}
        ),
    )
    ctx: dict[str, object] = {}
    await startup(ctx)
    try:
        assert "session_factory" in ctx and "redis" in ctx and "handlers" in ctx
        relayed = await relay_outbox_job(ctx)
        assert relayed == 0
    finally:
        await shutdown(ctx)


async def test_in_process_relay_delivers_right_after_commit_without_worker(
    db_engine: AsyncEngine,
    redis_client: Redis,
) -> None:
    from app.services.inprocess_relay import InProcessOutboxRelay

    session_factory = create_session_factory(db_engine)
    delivered = asyncio.Event()
    seen: list[str] = []

    async def handle(event: OutboxEvent, *, redis: Redis) -> None:
        _ = redis
        seen.append(str(event.id))
        delivered.set()

    # Long sweep: delivery must come from the after-commit wakeup, not polling.
    relay = InProcessOutboxRelay(
        session_factory, handlers={"test.inprocess": handle}, redis=redis_client, sweep_seconds=3600
    )
    relay.start()
    event_id = None
    try:
        await asyncio.sleep(0.2)  # let the startup drain finish
        async with session_factory() as db:
            evt = emit(db, "test.inprocess", {"n": 1})
            await db.commit()
            event_id = evt.id
        await asyncio.wait_for(delivered.wait(), timeout=5)
        assert seen == [str(event_id)]
        status = None
        for _ in range(50):  # the relay marks the row done right after the handler returns
            async with session_factory() as db:
                query = select(OutboxEvent.status).where(OutboxEvent.id == event_id)
                status = (await db.execute(query)).scalar_one()
            if status == OutboxStatus.DONE:
                break
            await asyncio.sleep(0.1)
        assert status == OutboxStatus.DONE
    finally:
        await relay.stop()
        if event_id is not None:
            async with session_factory() as db:
                await db.execute(delete(OutboxEvent).where(OutboxEvent.id == event_id))
                await db.commit()
