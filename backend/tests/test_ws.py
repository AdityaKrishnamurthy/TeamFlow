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
from app.models.enums import ProjectRole
from app.models.project import Project, ProjectMember
from app.models.user import User
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession


class ASGIWebSocketSession:
    """In-process async ASGI WebSocket test driver running on the pytest event loop."""

    def __init__(
        self,
        app: FastAPI,
        path: str,
        *,
        query_string: str = "",
        headers: list[tuple[bytes, bytes]] | None = None,
    ) -> None:
        self.app = app
        self.in_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.out_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.accepted = False
        self.close_code: int | None = None
        self.close_reason: str | None = None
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

    async def receive_json(self) -> dict[str, Any]:
        async with asyncio.timeout(5.0):
            while True:
                msg = await self.out_queue.get()
                if msg["type"] == "websocket.send":
                    return json.loads(msg["text"])  # type: ignore[no-any-return]
                if msg["type"] == "websocket.close":
                    self.close_code = msg.get("code")
                    self.close_reason = msg.get("reason")
                    raise ConnectionError(f"WebSocket closed with code {self.close_code}")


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
