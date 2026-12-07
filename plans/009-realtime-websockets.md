# Plan 009 — Real-time board updates (WebSockets + Redis pub/sub)

## Goal
When anyone changes a board, every connected member sees it within a second, even with several API instances.

## Concepts you will learn
WebSockets vs polling vs SSE · authenticating a socket · pub/sub fan-out across instances · heartbeats · presence with expiring keys · backpressure.

## Drift check
```bash
git log --oneline -5; cd backend && uv run pytest -q
```

## Scope
- `WS /projects/{id}/ws?token=<access-token>`: validate the token and `PROJECT_VIEW` before accepting; close with 4401/4403 otherwise.
- Each instance subscribes to `project:{id}` for its connected clients and forwards messages: `{type, data, version}` where type is `task.created|task.updated|task.moved|task.deleted|comment.created|presence`.
- Messages come from the outbox relay (plan 008), so sockets never announce uncommitted changes.
- Presence: `SET presence:{project}:{user} EX 30` on connect and heartbeat; broadcast join/leave; `GET /projects/{id}/presence`.
- Ping every 20 s; drop dead clients; bounded per-connection send queue (drop the slowest client instead of blocking).
- Cross-instance test with two uvicorn processes.

## Steps
1. Authenticated socket → `Add authenticated project WebSocket endpoint`
2. Pub/sub fan-out → `Fan out board events across instances with Redis pub/sub`
3. Presence + heartbeats → `Add presence tracking and heartbeats`
4. Cross-instance test → `Test real-time delivery across two API instances`

## Acceptance criteria
- Unauthenticated and non-member sockets are rejected (tested).
- Cross-instance delivery in under 1 s (tested, timing recorded).
- Rolled-back changes produce no socket message (tested).

## Verification
```bash
cd backend && uv run pytest -q
```

## Notes to write
`docs/notes/009-realtime.md`: why pub/sub is needed with multiple instances; WebSocket vs SSE.

## Completion record
- Status: Done
- Verification output: `uv run ruff format --check . && uv run ruff check . && uv run mypy app && uv run pytest -q` -> `111 passed, 3 warnings in 36.17s` (includes 7 WS/realtime tests covering 4401/4403 auth, rollback silence, bounded queue slow-consumer drop, Redis EX 30 presence + heartbeat, and live task create/move propagation across two separate `uvicorn` processes in `< 1s`).
- Commits: `d34d28c` Add authenticated project WebSocket endpoint; `e84637f` Fan out board events across instances with Redis pub/sub; `8082573` Add presence tracking and heartbeats; Test real-time delivery across two API instances
- Known limitations: Rejecting unauthenticated WS handshakes before `accept()` sends `4401`/`4403` cleanly at the ASGI layer, whereas raw `uvicorn` logs HTTP 403 handshake rejection to external WS clients before protocol upgrade (frontend handles reconnect/re-auth on close cleanly).
