# Notes 009 — Real-time Board Updates & Presence

## Concepts Used

1. **Pre-Accept WebSocket Authentication (`authorize_ws_project_access`)**
   - Browsers cannot set custom `Authorization` headers during a WebSocket handshake (`new WebSocket(url)`), so we pass the short-lived JWT access token via `?token=<access-token>` (with `Authorization: Bearer ...` fallback for non-browser clients).
   - `authorize_ws_project_access` validates the JWT and verifies `Action.PROJECT_VIEW` membership **before** calling `websocket.accept()`, closing immediately with WebSocket application code `4401` (auth failure) or `4403` (non-member / insufficient role).
   - **Short-lived DB session:** `_open_ws_auth_db` acquires an `AsyncSession` only for handshake validation and releases it before keeping the socket open, preventing long-lived WebSocket connections from exhausting PostgreSQL's connection pool.

2. **Cross-Instance Fan-Out with Redis Pub/Sub (`RealtimeManager`)**
   - In-memory room dictionaries only work on a single API process. By subscribing each active project room on an instance to Redis channel `project:{project_id}`, events committed on Instance A and published by the `arq` worker (`board.changed` outbox handler) reach WebSocket clients connected to Instance B.
   - Instead of opening one Redis subscription per connected socket, `RealtimeManager` ref-counts **one Redis Pub/Sub listener task per active project per instance**, subscribing when the first local viewer connects and tearing down automatically when the last local viewer leaves.

3. **Backpressure with Bounded Per-Connection Queues**
   - Each `ClientConnection` gets a bounded `asyncio.Queue(maxsize=64)` drained by its own `_writer_loop`. If a slow/stalled TCP client lets its queue fill up, `broadcast_local` evicts that client (`1008 Slow consumer`) instead of blocking the Redis listener or fast clients in the same project.

4. **Redis Presence & Heartbeats**
   - On connect, TeamFlow writes `presence:{project_id}:{user_id}` with `EX 30` (30-second TTL) and broadcasts `{"type": "presence", "data": {"action": "joined", ...}}` across `project:{project_id}`.
   - A per-connection `_heartbeat_loop` sends `{"type": "ping"}` every 20 seconds; client `pong` replies extend the Redis TTL to 30 seconds. If a process dies ungracefully, the key expires automatically and `GET /projects/{project_id}/presence` lazily prunes stale IDs from `presence:users:{project_id}`.
   - `presence:conns:{project_id}:{user_id}` tracks active socket IDs per user so closing one browser tab while another remains open does not falsely mark the user offline.

5. **Outbox Guarantee Holds for Live Updates**
   - Because `board.changed` rows are written inside the same Postgres transaction as task/comment mutations and relayed only after commit, rolled-back requests never reach Redis Pub/Sub or connected WebSocket clients.

---

## Interview Q&A

1. **Why publish to Redis Pub/Sub from the outbox worker instead of calling `broadcast_local()` directly inside FastAPI routes?**
   Calling `broadcast_local()` inside a route only updates clients connected to that single API worker process and can leak phantom updates if the DB transaction later rolls back. Routing through the transactional outbox and Redis Pub/Sub guarantees committed-only events fan out to every API instance.

2. **Why should a WebSocket handler never inject `Depends(get_db)` for its whole lifetime?**
   `Depends(get_db)` holds a database connection from SQLAlchemy's pool until the endpoint returns. With 500 idle WebSockets open for hours, the connection pool (`pool_size=10`, `max_overflow=20`) would stall HTTP requests. Acquiring and releasing the DB session strictly before `websocket.accept()` keeps DB connections idle only for milliseconds.

3. **What happens if one user on a 2G mobile connection stops reading from their WebSocket while the board is busy?**
   Without bounded buffers, an unbounded queue leaks memory or awaiting `websocket.send_text` inline blocks every other client in the room. With a bounded per-client `asyncio.Queue(maxsize=64)`, only the saturated client is evicted (`1008 Slow consumer`), and reconnects cleanly via client state sync.

4. **How do you prevent a user with two open browser tabs from flickering offline when they close one tab?**
   Track individual `connection_id` tokens in a Redis set (`presence:conns:{project_id}:{user_id}`) and only delete `presence:{project_id}:{user_id}` and publish a `left` event when `SCARD` hits zero (or when the 30-second TTL expires).

5. **Why send application-level JSON `{"type": "ping"}` instead of relying solely on WebSocket control frames?**
   Browser JavaScript `WebSocket` APIs handle RFC 6455 control pings internally without firing JS events, so the frontend cannot tell whether the connection is silently hung. Explicit JSON `ping`/`pong` messages give both client health timers and Redis presence TTL refresh end-to-end visibility.
