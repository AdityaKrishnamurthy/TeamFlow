import contextlib
import inspect
import json
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, WebSocket, WebSocketDisconnect
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.redis import create_redis_client, get_redis
from app.db.session import get_db, get_session_factory
from app.permissions import (
    Action,
    ProjectContext,
    WebSocketAuthError,
    authorize_ws_project_access,
    require,
)
from app.realtime import RealtimeManager
from app.schemas.realtime import PresenceResponse

router = APIRouter(tags=["realtime"])


@asynccontextmanager
async def _open_ws_auth_db(websocket: WebSocket) -> AsyncGenerator[AsyncSession, None]:
    """Acquire a short-lived DB session only for WebSocket handshake authorization."""
    override = websocket.app.dependency_overrides.get(get_db)
    if override is not None:
        result = override()
        if inspect.isasyncgen(result):
            db = await anext(result)
            try:
                yield db
            finally:
                await result.aclose()
            return

    factory = get_session_factory()
    async with factory() as db:
        yield db


async def _resolve_ws_redis(websocket: WebSocket, settings: Settings) -> Redis:
    """Resolve the Redis client from dependency overrides or app state."""
    override = websocket.app.dependency_overrides.get(get_redis)
    if override is not None:
        client = override()
        if inspect.isawaitable(client):
            return await client  # type: ignore[no-any-return]
        return client  # type: ignore[no-any-return]

    state_redis: Redis | None = getattr(websocket.app.state, "redis", None)
    if state_redis is None:
        state_redis = create_redis_client(settings.redis_url)
        websocket.app.state.redis = state_redis
    return state_redis


def _get_realtime_manager(websocket: WebSocket) -> RealtimeManager:
    """Retrieve or lazily construct the application RealtimeManager."""
    manager: RealtimeManager | None = getattr(websocket.app.state, "realtime", None)
    if manager is None:
        manager = RealtimeManager()
        websocket.app.state.realtime = manager
    return manager


def _extract_ws_token(websocket: WebSocket, query_token: str | None) -> str | None:
    """Extract JWT from ?token= query parameter or Authorization Bearer header."""
    if query_token:
        return query_token
    auth_header = websocket.headers.get("authorization")
    if auth_header and auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip() or None
    return None


def _is_heartbeat_message(raw_message: str) -> str | None:
    """Return 'pong' or 'ping' when the client sends a heartbeat message."""
    stripped = raw_message.strip()
    if stripped in {"ping", "pong"}:
        return stripped
    try:
        parsed = json.loads(stripped)
    except ValueError:
        return None
    if isinstance(parsed, dict):
        msg_type = parsed.get("type")
        if msg_type in {"ping", "pong"}:
            return str(msg_type)
    return None


@router.websocket("/projects/{project_id}/ws")
async def project_websocket(
    websocket: WebSocket,
    project_id: uuid.UUID,
    token: str | None = Query(default=None),
) -> None:
    """Authenticated WebSocket stream for live project board updates and presence."""
    settings: Settings = getattr(websocket.app.state, "settings", None) or get_settings()
    raw_token = _extract_ws_token(websocket, token)

    try:
        async with _open_ws_auth_db(websocket) as db:
            ctx = await authorize_ws_project_access(
                db,
                project_id=project_id,
                token=raw_token,
                settings=settings,
            )
    except WebSocketAuthError as exc:
        await websocket.close(code=exc.code, reason=exc.reason)
        return

    redis = await _resolve_ws_redis(websocket, settings)
    manager = _get_realtime_manager(websocket)
    conn = await manager.connect(
        project_id=str(project_id),
        user_id=ctx.user.id,
        user_name=ctx.user.name,
        websocket=websocket,
        redis=redis,
    )

    try:
        while not conn.closed:
            raw_text = await websocket.receive_text()
            hb_type = _is_heartbeat_message(raw_text)
            if hb_type is not None:
                await manager.refresh_presence(
                    redis=redis,
                    project_id=str(project_id),
                    user_id=ctx.user.id,
                    user_name=ctx.user.name,
                    connection_id=conn.connection_id,
                )
                if hb_type == "ping":
                    with contextlib.suppress(Exception):
                        conn.send_queue.put_nowait(manager.build_event("pong", {}))
    except WebSocketDisconnect:
        pass
    finally:
        with contextlib.suppress(Exception):
            await manager.disconnect(conn, redis=redis)


@router.get("/projects/{project_id}/presence", response_model=PresenceResponse)
async def get_project_presence(
    request: Request,
    ctx: Annotated[ProjectContext, Depends(require(Action.PROJECT_VIEW))],
    redis: Annotated[Redis, Depends(get_redis)],
) -> PresenceResponse:
    """Return active project board viewers/editors currently registered in Redis presence."""
    manager: RealtimeManager | None = getattr(request.app.state, "realtime", None)
    if manager is None:
        manager = RealtimeManager()
        request.app.state.realtime = manager
    users = await manager.list_presence(redis=redis, project_id=str(ctx.project.id))
    return PresenceResponse(project_id=ctx.project.id, users=users)
