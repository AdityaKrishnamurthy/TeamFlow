import asyncio
import contextlib
import json
import uuid
from dataclasses import dataclass, field

from fastapi import WebSocket, WebSocketDisconnect
from redis.asyncio import Redis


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
        """Accept a pre-authenticated WebSocket, join its room, and start fan-out."""
        await websocket.accept()
        conn = ClientConnection(
            connection_id=uuid.uuid4().hex,
            project_id=project_id,
            user_id=user_id,
            user_name=user_name,
            websocket=websocket,
            send_queue=asyncio.Queue(maxsize=self.max_queue_size),
        )
        conn.writer_task = asyncio.create_task(self._writer_loop(conn))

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

        return conn

    async def disconnect(self, conn: ClientConnection) -> None:
        """Unregister a client connection and tear down idle per-project subscriptions."""
        if conn.closed and conn.writer_task is None:
            return
        conn.closed = True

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
        """Cancel all active subscriber and writer tasks during application shutdown."""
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
            if conn.writer_task is not None and not conn.writer_task.done():
                conn.writer_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await conn.writer_task
            with contextlib.suppress(Exception):
                await conn.websocket.close(code=1001, reason="Server shutting down")
