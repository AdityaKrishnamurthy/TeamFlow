import asyncio
import contextlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from fastapi import WebSocket, WebSocketDisconnect
from redis.asyncio import Redis

from app.schemas.realtime import PresenceUser


@dataclass(eq=False, slots=True)
class ClientConnection:
    """Single authenticated WebSocket connection subscribed to one project."""

    connection_id: str
    project_id: str
    user_id: uuid.UUID
    user_name: str
    websocket: WebSocket
    send_queue: asyncio.Queue[str]
    writer_task: asyncio.Task[None] | None = field(default=None)
    heartbeat_task: asyncio.Task[None] | None = field(default=None)
    closed: bool = False


class RealtimeManager:
    """Manages per-project WebSocket rooms, bounded outbound queues, Redis Pub/Sub, and presence."""

    def __init__(
        self,
        *,
        max_queue_size: int = 64,
        heartbeat_interval_seconds: float = 20.0,
        presence_ttl_seconds: int = 30,
    ) -> None:
        self.max_queue_size = max_queue_size
        self.heartbeat_interval_seconds = heartbeat_interval_seconds
        self.presence_ttl_seconds = presence_ttl_seconds
        self._rooms: dict[str, set[ClientConnection]] = {}
        self._sub_tasks: dict[str, asyncio.Task[None]] = {}
        self._sub_ready: dict[str, asyncio.Event] = {}
        self._lock = asyncio.Lock()

    async def connect(
        self,
        *,
        project_id: str,
        user_id: uuid.UUID,
        user_name: str,
        websocket: WebSocket,
        redis: Redis,
    ) -> ClientConnection:
        """Accept a pre-authenticated WebSocket, join its room, and start fan-out and presence."""
        conn = ClientConnection(
            connection_id=uuid.uuid4().hex,
            project_id=project_id,
            user_id=user_id,
            user_name=user_name,
            websocket=websocket,
            send_queue=asyncio.Queue(maxsize=self.max_queue_size),
        )

        async with self._lock:
            room = self._rooms.setdefault(project_id, set())
            room.add(conn)
            ready_event = self._sub_ready.get(project_id)
            if project_id not in self._sub_tasks:
                ready_event = asyncio.Event()
                self._sub_ready[project_id] = ready_event
                self._sub_tasks[project_id] = asyncio.create_task(
                    self._redis_subscriber_loop(project_id, redis, ready_event)
                )

        if ready_event is not None:
            await asyncio.wait_for(ready_event.wait(), timeout=5.0)

        await self._mark_presence_online(
            redis=redis,
            project_id=project_id,
            user_id=user_id,
            user_name=user_name,
            connection_id=conn.connection_id,
        )
        try:
            await websocket.accept()
        except Exception:
            await self.disconnect(conn, redis=redis)
            raise

        conn.writer_task = asyncio.create_task(self._writer_loop(conn))
        conn.heartbeat_task = asyncio.create_task(self._heartbeat_loop(conn))
        return conn

    async def disconnect(self, conn: ClientConnection, *, redis: Redis | None = None) -> None:
        """Unregister a client connection, update presence, and tear down idle subscriptions."""
        if conn.closed and conn.writer_task is None and conn.heartbeat_task is None:
            return
        conn.closed = True

        heartbeat = conn.heartbeat_task
        conn.heartbeat_task = None
        if (
            heartbeat is not None
            and not heartbeat.done()
            and heartbeat is not asyncio.current_task()
        ):
            heartbeat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await heartbeat

        if redis is not None:
            with contextlib.suppress(Exception):
                await self._mark_presence_offline(
                    redis=redis,
                    project_id=conn.project_id,
                    user_id=conn.user_id,
                    user_name=conn.user_name,
                    connection_id=conn.connection_id,
                )

        sub_to_cancel: asyncio.Task[None] | None = None
        async with self._lock:
            room = self._rooms.get(conn.project_id)
            if room is not None:
                room.discard(conn)
                if not room:
                    self._rooms.pop(conn.project_id, None)
                    self._sub_ready.pop(conn.project_id, None)
                    sub_to_cancel = self._sub_tasks.pop(conn.project_id, None)

        if sub_to_cancel is not None and not sub_to_cancel.done():
            sub_to_cancel.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sub_to_cancel

        writer = conn.writer_task
        conn.writer_task = None
        if writer is not None and not writer.done() and writer is not asyncio.current_task():
            writer.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await writer

    async def refresh_presence(
        self,
        *,
        redis: Redis,
        project_id: str,
        user_id: uuid.UUID,
        user_name: str,
        connection_id: str,
    ) -> None:
        """Extend the user's Redis presence TTL to presence_ttl_seconds."""
        presence_key = f"presence:{project_id}:{user_id}"
        index_key = f"presence:users:{project_id}"
        conns_key = f"presence:conns:{project_id}:{user_id}"
        payload = json.dumps({"user_id": str(user_id), "name": user_name})
        async with redis.pipeline(transaction=True) as pipe:
            pipe.set(presence_key, payload, ex=self.presence_ttl_seconds)
            pipe.sadd(index_key, str(user_id))
            pipe.expire(index_key, self.presence_ttl_seconds * 4)
            pipe.sadd(conns_key, connection_id)
            pipe.expire(conns_key, self.presence_ttl_seconds * 4)
            await pipe.execute()

    async def list_presence(self, *, redis: Redis, project_id: str) -> list[PresenceUser]:
        """Return currently active users for a project, pruning expired presence IDs lazily."""
        index_key = f"presence:users:{project_id}"
        raw_members = await redis.smembers(index_key)  # type: ignore[misc]
        member_ids = sorted(
            m.decode("utf-8") if isinstance(m, bytes) else str(m) for m in raw_members
        )
        if not member_ids:
            return []

        keys = [f"presence:{project_id}:{uid}" for uid in member_ids]
        values = await redis.mget(keys)
        users: list[PresenceUser] = []
        stale_ids: list[str] = []
        for uid, raw_val in zip(member_ids, values, strict=True):
            if raw_val is None:
                stale_ids.append(uid)
                continue
            decoded = json.loads(raw_val.decode("utf-8") if isinstance(raw_val, bytes) else raw_val)
            users.append(
                PresenceUser(
                    user_id=uuid.UUID(str(decoded["user_id"])),
                    name=str(decoded["name"]),
                )
            )
        if stale_ids:
            await redis.srem(index_key, *stale_ids)  # type: ignore[misc]
        return users

    async def _mark_presence_online(
        self,
        *,
        redis: Redis,
        project_id: str,
        user_id: uuid.UUID,
        user_name: str,
        connection_id: str,
    ) -> None:
        presence_key = f"presence:{project_id}:{user_id}"
        was_online = bool(await redis.exists(presence_key))
        await self.refresh_presence(
            redis=redis,
            project_id=project_id,
            user_id=user_id,
            user_name=user_name,
            connection_id=connection_id,
        )
        if not was_online:
            users = await self.list_presence(redis=redis, project_id=project_id)
            event = self.build_event(
                "presence",
                {
                    "action": "joined",
                    "user_id": str(user_id),
                    "name": user_name,
                    "users": [u.model_dump(mode="json") for u in users],
                },
                actor_id=str(user_id),
            )
            await redis.publish(f"project:{project_id}", event)

    async def _mark_presence_offline(
        self,
        *,
        redis: Redis,
        project_id: str,
        user_id: uuid.UUID,
        user_name: str,
        connection_id: str,
    ) -> None:
        presence_key = f"presence:{project_id}:{user_id}"
        index_key = f"presence:users:{project_id}"
        conns_key = f"presence:conns:{project_id}:{user_id}"
        await redis.srem(conns_key, connection_id)  # type: ignore[misc]
        remaining = int(await redis.scard(conns_key))  # type: ignore[misc]
        if remaining > 0:
            return
        await redis.delete(presence_key, conns_key)
        await redis.srem(index_key, str(user_id))  # type: ignore[misc]
        users = await self.list_presence(redis=redis, project_id=project_id)
        event = self.build_event(
            "presence",
            {
                "action": "left",
                "user_id": str(user_id),
                "name": user_name,
                "users": [u.model_dump(mode="json") for u in users],
            },
            actor_id=str(user_id),
        )
        await redis.publish(f"project:{project_id}", event)

    async def broadcast_local(self, project_id: str, raw_message: str) -> None:
        """Enqueue a serialized event onto every client in the room, dropping overflowed clients."""
        async with self._lock:
            targets = list(self._rooms.get(project_id, ()))

        overflowed: list[ClientConnection] = []
        for conn in targets:
            if conn.closed:
                continue
            try:
                conn.send_queue.put_nowait(raw_message)
            except asyncio.QueueFull:
                overflowed.append(conn)

        for conn in overflowed:
            await self._drop_slow_client(conn)

    async def _drop_slow_client(self, conn: ClientConnection) -> None:
        """Unregister and close a client whose outbound send queue saturated."""
        await self.disconnect(conn)
        with contextlib.suppress(Exception):
            await conn.websocket.close(code=1008, reason="Slow consumer")

    async def _writer_loop(self, conn: ClientConnection) -> None:
        """Drain bounded queue to the client's WebSocket until closed or disconnected."""
        try:
            while not conn.closed:
                payload = await conn.send_queue.get()
                await conn.websocket.send_text(payload)
        except (asyncio.CancelledError, WebSocketDisconnect, RuntimeError, OSError):
            pass
        finally:
            conn.closed = True

    async def _heartbeat_loop(self, conn: ClientConnection) -> None:
        """Emit periodic ping events every heartbeat_interval_seconds."""
        try:
            while not conn.closed:
                await asyncio.sleep(self.heartbeat_interval_seconds)
                if conn.closed:
                    break
                ping_payload = self.build_event("ping", {"ts": datetime.now(UTC).isoformat()})
                try:
                    conn.send_queue.put_nowait(ping_payload)
                except asyncio.QueueFull:
                    await self._drop_slow_client(conn)
                    break
        except asyncio.CancelledError:
            raise

    async def _redis_subscriber_loop(
        self,
        project_id: str,
        redis: Redis,
        ready_event: asyncio.Event,
    ) -> None:
        """Subscribe to Redis pub/sub channel project:{id} and forward messages locally."""
        pubsub = redis.pubsub()
        channel = f"project:{project_id}"
        try:
            await pubsub.subscribe(channel)
            ready_event.set()
            async for message in pubsub.listen():
                if message.get("type") == "message":
                    data = message.get("data")
                    if isinstance(data, bytes):
                        data = data.decode("utf-8")
                    if isinstance(data, str):
                        await self.broadcast_local(project_id, data)
        except asyncio.CancelledError:
            ready_event.set()
            raise
        except Exception:
            ready_event.set()
        finally:
            with contextlib.suppress(Exception):
                await pubsub.unsubscribe(channel)
                await pubsub.aclose()  # type: ignore[no-untyped-call]

    def build_event(
        self,
        event_type: str,
        data: object,
        *,
        version: int | None = None,
        actor_id: str | None = None,
    ) -> str:
        """Serialize a board or presence envelope matching outbox_handlers."""
        return json.dumps(
            {
                "type": event_type,
                "data": data,
                "version": version,
                "actor_id": actor_id,
            }
        )

    def connection_count(self, project_id: str | None = None) -> int:
        """Return total active connections, or active connections for one project."""
        if project_id is not None:
            return len(self._rooms.get(project_id, ()))
        return sum(len(room) for room in self._rooms.values())

    async def shutdown(self) -> None:
        """Cancel all active subscriber, heartbeat, and writer tasks during shutdown."""
        async with self._lock:
            conns = [conn for room in self._rooms.values() for conn in room]
            tasks = list(self._sub_tasks.values())
            self._rooms.clear()
            self._sub_ready.clear()
            self._sub_tasks.clear()

        for task in tasks:
            if not task.done():
                task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task

        for conn in conns:
            conn.closed = True
            if conn.heartbeat_task is not None and not conn.heartbeat_task.done():
                conn.heartbeat_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await conn.heartbeat_task
            if conn.writer_task is not None and not conn.writer_task.done():
                conn.writer_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await conn.writer_task
            with contextlib.suppress(Exception):
                await conn.websocket.close(code=1001, reason="Server shutting down")
