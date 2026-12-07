import asyncio
import contextlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from app.auth.passwords import hash_password
from app.auth.tokens import create_access_token
from app.core.config import Settings
from app.db.session import create_session_factory
from app.models.activity import ActivityLog
from app.models.enums import ProjectRole, TaskPriority, TaskStatus
from app.models.outbox import OutboxEvent
from app.models.project import Project, ProjectMember
from app.models.task import Task
from app.models.user import User
from app.outbox import emit
from app.realtime import RealtimeManager
from app.services.outbox_handlers import build_outbox_handlers
from app.services.outbox_relay import relay_once
from app.services.tasks import create_task
from fastapi import FastAPI
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession


class ASGIWebSocketSession:
    """In-process async ASGI WebSocket test driver running on the pytest event loop."""

    def __init__(
        self,
        app: FastAPI,
        path: str,
        *,
        query_string: str = "",
        headers: list[tuple[bytes, bytes]] | None = None,
        send_gate: asyncio.Event | None = None,
    ) -> None:
        self.app = app
        self.in_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.out_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.accepted = False
        self.close_code: int | None = None
        self.close_reason: str | None = None
        self.send_gate = send_gate
        self._task: asyncio.Task[None] | None = None
        self.scope: dict[str, Any] = {
            "type": "websocket",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "scheme": "ws",
            "path": path,
            "raw_path": path.encode("ascii"),
            "query_string": query_string.encode("ascii"),
            "headers": headers or [(b"host", b"testserver")],
            "client": ("127.0.0.1", 50000),
            "server": ("testserver", 80),
            "subprotocols": [],
            "state": {},
        }

    async def __aenter__(self) -> "ASGIWebSocketSession":
        async def receive() -> dict[str, Any]:
            return await self.in_queue.get()

        async def send(message: dict[str, Any]) -> None:
            if self.send_gate is not None and message.get("type") == "websocket.send":
                await self.send_gate.wait()
            await self.out_queue.put(message)

        await self.in_queue.put({"type": "websocket.connect"})
        self._task = asyncio.create_task(self.app(self.scope, receive, send))
        first = await asyncio.wait_for(self.out_queue.get(), timeout=5.0)
        if first["type"] == "websocket.accept":
            self.accepted = True
        elif first["type"] == "websocket.close":
            self.close_code = first.get("code")
            self.close_reason = first.get("reason")
            if self._task is not None:
                await asyncio.wait_for(self._task, timeout=5.0)
        else:
            raise AssertionError(f"Unexpected initial ASGI WS message: {first!r}")
        return self

    async def __aexit__(self, *_exc: object) -> None:
        if self._task is not None and not self._task.done():
            await self.in_queue.put({"type": "websocket.disconnect", "code": 1000})
            with contextlib.suppress(asyncio.TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(self._task, timeout=5.0)
            if not self._task.done():
                self._task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await self._task

    async def send_text(self, text: str) -> None:
        await self.in_queue.put({"type": "websocket.receive", "text": text})

    async def receive_json(self, *, ignore_types: set[str] | None = None) -> dict[str, Any]:
        async with asyncio.timeout(5.0):
            while True:
                msg = await self.out_queue.get()
                if msg["type"] == "websocket.send":
                    payload: dict[str, Any] = json.loads(msg["text"])
                    if ignore_types and payload.get("type") in ignore_types:
                        continue
                    return payload
                if msg["type"] == "websocket.close":
                    self.close_code = msg.get("code")
                    self.close_reason = msg.get("reason")
                    raise ConnectionError(f"WebSocket closed with code {self.close_code}")

    async def drain_messages(self) -> list[dict[str, Any]]:
        drained: list[dict[str, Any]] = []
        await asyncio.sleep(0.05)
        while not self.out_queue.empty():
            msg = self.out_queue.get_nowait()
            if msg["type"] == "websocket.send":
                drained.append(json.loads(msg["text"]))
        return drained


async def _setup_ws_project(
    db_session: AsyncSession,
    settings: Settings,
) -> tuple[Project, User, str, User, str, User, str]:
    owner = User(email="ws-owner@example.com", name="WS Owner", password_hash=hash_password("pw"))
    viewer = User(
        email="ws-viewer@example.com", name="WS Viewer", password_hash=hash_password("pw")
    )
    outsider = User(
        email="ws-outsider@example.com", name="WS Outsider", password_hash=hash_password("pw")
    )
    db_session.add_all([owner, viewer, outsider])
    await db_session.flush()

    project = Project(name="Realtime Project", owner_id=owner.id)
    db_session.add(project)
    await db_session.flush()

    db_session.add_all(
        [
            ProjectMember(project_id=project.id, user_id=owner.id, role=ProjectRole.OWNER),
            ProjectMember(project_id=project.id, user_id=viewer.id, role=ProjectRole.VIEWER),
        ]
    )
    await db_session.commit()

    owner_token, _ = create_access_token(owner.id, settings)
    viewer_token, _ = create_access_token(viewer.id, settings)
    outsider_token, _ = create_access_token(outsider.id, settings)
    return project, owner, owner_token, viewer, viewer_token, outsider, outsider_token


async def test_ws_rejects_missing_or_invalid_token_with_4401(
    test_app: FastAPI,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    project, _, _, _, _, _, _ = await _setup_ws_project(db_session, test_settings)

    # Missing token
    async with ASGIWebSocketSession(test_app, f"/projects/{project.id}/ws") as ws:
        assert ws.accepted is False
        assert ws.close_code == 4401

    # Garbage token
    async with ASGIWebSocketSession(
        test_app, f"/projects/{project.id}/ws", query_string="token=not-a-jwt"
    ) as ws:
        assert ws.accepted is False
        assert ws.close_code == 4401

    # Expired token
    now = datetime.now(UTC)
    expired = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "iat": int((now - timedelta(minutes=30)).timestamp()),
            "exp": int((now - timedelta(minutes=15)).timestamp()),
            "jti": str(uuid.uuid4()),
        },
        test_settings.jwt_secret,
        algorithm="HS256",
    )
    async with ASGIWebSocketSession(
        test_app, f"/projects/{project.id}/ws", query_string=f"token={expired}"
    ) as ws:
        assert ws.accepted is False
        assert ws.close_code == 4401


async def test_ws_rejects_non_member_and_unknown_project_with_4403(
    test_app: FastAPI,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    project, _, _, _, _, _, outsider_token = await _setup_ws_project(db_session, test_settings)

    # Valid JWT but not a project member
    async with ASGIWebSocketSession(
        test_app, f"/projects/{project.id}/ws", query_string=f"token={outsider_token}"
    ) as ws:
        assert ws.accepted is False
        assert ws.close_code == 4403

    # Nonexistent project
    async with ASGIWebSocketSession(
        test_app, f"/projects/{uuid.uuid4()}/ws", query_string=f"token={outsider_token}"
    ) as ws:
        assert ws.accepted is False
        assert ws.close_code == 4403


async def test_ws_accepts_member_and_viewer_then_cleans_up_on_disconnect(
    test_app: FastAPI,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    project, _, owner_token, _, viewer_token, _, _ = await _setup_ws_project(
        db_session, test_settings
    )
    manager = test_app.state.realtime

    async with (
        ASGIWebSocketSession(
            test_app, f"/projects/{project.id}/ws", query_string=f"token={owner_token}"
        ) as ws_owner,
        ASGIWebSocketSession(
            test_app, f"/projects/{project.id}/ws", query_string=f"token={viewer_token}"
        ) as ws_viewer,
    ):
        assert ws_owner.accepted is True
        assert ws_viewer.accepted is True
        assert manager.connection_count(str(project.id)) == 2

    # Wait briefly for task teardown after disconnect
    await asyncio.sleep(0.05)
    assert manager.connection_count(str(project.id)) == 0


async def test_ws_fans_out_committed_board_events_and_ignores_rollback(
    test_app: FastAPI,
    db_engine: AsyncEngine,
    redis_client: Redis,
    test_settings: Settings,
) -> None:
    session_factory = create_session_factory(db_engine)
    async with session_factory() as setup_db:
        project, owner, owner_token, _, viewer_token, _, _ = await _setup_ws_project(
            setup_db, test_settings
        )

    async def _empty_relay_db() -> Any:
        async with session_factory() as s:
            yield s

    test_app.dependency_overrides.clear()
    from app.db.redis import get_redis
    from app.db.session import get_db

    async def _override_redis() -> Redis:
        return redis_client

    test_app.dependency_overrides[get_db] = _empty_relay_db
    test_app.dependency_overrides[get_redis] = _override_redis

    try:
        async with (
            ASGIWebSocketSession(
                test_app, f"/projects/{project.id}/ws", query_string=f"token={owner_token}"
            ) as ws_owner,
            ASGIWebSocketSession(
                test_app, f"/projects/{project.id}/ws", query_string=f"token={viewer_token}"
            ) as ws_viewer,
        ):
            # Drain initial presence join broadcasts before testing rollback
            await ws_owner.drain_messages()
            await ws_viewer.drain_messages()

            # Uncommitted / rolled-back task creation must NOT publish to WS clients
            async with session_factory() as rolled_back_db:
                emit(
                    rolled_back_db,
                    "board.changed",
                    {
                        "project_id": str(project.id),
                        "type": "task.created",
                        "version": 1,
                        "actor_id": str(owner.id),
                        "data": {"title": "Rolled back task"},
                    },
                )
                await rolled_back_db.flush()
                await rolled_back_db.rollback()

            handlers = build_outbox_handlers(test_settings)
            processed = await relay_once(session_factory, redis=redis_client, handlers=handlers)
            assert processed == 0
            assert ws_owner.out_queue.empty()
            assert ws_viewer.out_queue.empty()

            # Committed task creation emits outbox -> relay -> Redis -> both WS clients
            async with session_factory() as commit_db:
                created = await create_task(
                    commit_db,
                    project_id=project.id,
                    creator_id=owner.id,
                    title="Live Kanban card",
                    description=None,
                    status=TaskStatus.TODO,
                    priority=TaskPriority.MEDIUM,
                    assignee_id=None,
                    due_date=None,
                )

            processed = await relay_once(session_factory, redis=redis_client, handlers=handlers)
            assert processed == 1

            msg_owner = await ws_owner.receive_json()
            msg_viewer = await ws_viewer.receive_json()
            assert msg_owner["type"] == "task.created"
            assert msg_owner["version"] == 1
            assert msg_owner["data"]["id"] == str(created.id)
            assert msg_owner["data"]["title"] == "Live Kanban card"
            assert msg_viewer == msg_owner
    finally:
        async with session_factory() as cleanup_db:
            await cleanup_db.execute(delete(OutboxEvent))
            await cleanup_db.execute(
                delete(ActivityLog).where(ActivityLog.project_id == project.id)
            )
            await cleanup_db.execute(delete(Task).where(Task.project_id == project.id))
            await cleanup_db.execute(
                delete(ProjectMember).where(ProjectMember.project_id == project.id)
            )
            await cleanup_db.execute(delete(Project).where(Project.id == project.id))
            await cleanup_db.execute(
                delete(User).where(
                    User.email.in_(
                        ["ws-owner@example.com", "ws-viewer@example.com", "ws-outsider@example.com"]
                    )
                )
            )
            await cleanup_db.commit()


async def test_ws_drops_slow_consumer_without_blocking_fast_client(
    test_app: FastAPI,
    db_session: AsyncSession,
    redis_client: Redis,
    test_settings: Settings,
) -> None:
    project, _, owner_token, _, viewer_token, _, _ = await _setup_ws_project(
        db_session, test_settings
    )
    bounded_manager = RealtimeManager(max_queue_size=2)
    test_app.state.realtime = bounded_manager
    slow_gate = asyncio.Event()

    async with (
        ASGIWebSocketSession(
            test_app, f"/projects/{project.id}/ws", query_string=f"token={owner_token}"
        ) as ws_fast,
        ASGIWebSocketSession(
            test_app,
            f"/projects/{project.id}/ws",
            query_string=f"token={viewer_token}",
            send_gate=slow_gate,
        ) as ws_slow,
    ):
        assert ws_fast.accepted and ws_slow.accepted
        assert bounded_manager.connection_count(str(project.id)) == 2

        # Send 5 events: slow client drains 1 stalled on send_gate, queues 2, overflows on #4.
        for idx in range(5):
            await redis_client.publish(
                f"project:{project.id}",
                bounded_manager.build_event("task.updated", {"seq": idx}, version=idx + 1),
            )
            await asyncio.sleep(0.02)

        received_fast = [
            await ws_fast.receive_json(ignore_types={"presence", "ping"}) for _ in range(5)
        ]
        assert [m["data"]["seq"] for m in received_fast] == [0, 1, 2, 3, 4]

        # Slow consumer was evicted cleanly
        assert bounded_manager.connection_count(str(project.id)) == 1
        slow_gate.set()
        await bounded_manager.shutdown()


async def test_ws_presence_ttl_heartbeat_and_join_leave_broadcast(
    client: AsyncClient,
    test_app: FastAPI,
    db_session: AsyncSession,
    redis_client: Redis,
    test_settings: Settings,
) -> None:
    project, owner, owner_token, viewer, viewer_token, _, outsider_token = await _setup_ws_project(
        db_session, test_settings
    )
    fast_hb_manager = RealtimeManager(heartbeat_interval_seconds=0.05, presence_ttl_seconds=30)
    test_app.state.realtime = fast_hb_manager

    # Outsider cannot inspect presence
    outsider_resp = await client.get(
        f"/projects/{project.id}/presence",
        headers={"Authorization": f"Bearer {outsider_token}"},
    )
    assert outsider_resp.status_code == 404

    async with ASGIWebSocketSession(
        test_app, f"/projects/{project.id}/ws", query_string=f"token={owner_token}"
    ) as ws_owner:
        owner_key = f"presence:{project.id}:{owner.id}"
        ttl = await redis_client.ttl(owner_key)
        assert 0 < ttl <= 30

        presence_resp = await client.get(
            f"/projects/{project.id}/presence",
            headers={"Authorization": f"Bearer {owner_token}"},
        )
        assert presence_resp.status_code == 200
        assert [u["user_id"] for u in presence_resp.json()["users"]] == [str(owner.id)]

        # Second tab for owner should keep owner online when closed later
        async with ASGIWebSocketSession(
            test_app, f"/projects/{project.id}/ws", query_string=f"token={owner_token}"
        ):
            pass
        assert await redis_client.exists(owner_key) == 1

        # Wait for ping heartbeat, send pong, verify TTL refreshed
        ping_msg = await ws_owner.receive_json(ignore_types={"presence"})
        assert ping_msg["type"] == "ping"
        await redis_client.expire(owner_key, 5)
        await ws_owner.send_text(json.dumps({"type": "pong"}))
        await asyncio.sleep(0.05)
        assert await redis_client.ttl(owner_key) > 10

        # Drain pings, connect viewer, assert join presence broadcast + endpoint list
        await ws_owner.drain_messages()
        async with ASGIWebSocketSession(
            test_app, f"/projects/{project.id}/ws", query_string=f"token={viewer_token}"
        ):
            joined_msg = await ws_owner.receive_json(ignore_types={"ping"})
            assert joined_msg["type"] == "presence"
            assert joined_msg["data"]["action"] == "joined"
            assert joined_msg["data"]["user_id"] == str(viewer.id)

            both_resp = await client.get(
                f"/projects/{project.id}/presence",
                headers={"Authorization": f"Bearer {owner_token}"},
            )
            assert {u["user_id"] for u in both_resp.json()["users"]} == {
                str(owner.id),
                str(viewer.id),
            }

        # After viewer disconnects, leave presence event arrives and REST reflects removal
        left_msg = await ws_owner.receive_json(ignore_types={"ping"})
        assert left_msg["type"] == "presence"
        assert left_msg["data"]["action"] == "left"
        assert left_msg["data"]["user_id"] == str(viewer.id)

        after_resp = await client.get(
            f"/projects/{project.id}/presence",
            headers={"Authorization": f"Bearer {owner_token}"},
        )
        assert [u["user_id"] for u in after_resp.json()["users"]] == [str(owner.id)]

    await fast_hb_manager.shutdown()
