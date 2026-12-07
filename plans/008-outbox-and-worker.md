# Plan 008 — Transactional outbox and background worker

## Goal
Reliable side effects (emails, notifications, real-time events): nothing is lost if the server crashes after a commit, and nothing is sent for a change that rolled back.

## Concepts you will learn
The dual-write problem · transactional outbox · at-least-once delivery and idempotent consumers · `SELECT … FOR UPDATE SKIP LOCKED` · exponential backoff with jitter · dead-letter handling.

## Drift check
```bash
git log --oneline -5; docker compose ps; cd backend && uv run pytest -q
```

## Scope
- `app/outbox.py`: `emit(session, event_type, payload)` inserts an `outbox_events` row in the caller's transaction. Emit from invitations (`invitation.created`), assignment (`task.assigned`), comments (`comment.created`) and every board change (`board.changed`, used in plan 009).
- Worker (arq, separate process `uv run arq app.worker.WorkerSettings`):
  - A relay job every second claims up to 100 due events with `FOR UPDATE SKIP LOCKED`, marks them `processing`, dispatches to handlers, marks `done`.
  - On failure: `attempts += 1`, `next_attempt_at = now + min(2^attempts, 300)s + jitter`; after 8 attempts → `dead` with `last_error`.
  - Handlers are idempotent (keyed by event id).
- Handlers: invitation and assignment emails over SMTP (Mailpit locally) with simple HTML templates; publish `board.changed` to Redis channel `project:{id}`.
- `GET /admin/outbox?status=dead` and `POST /admin/outbox/{id}/retry` (guarded by an `ADMIN_EMAILS` env setting).
- Worker added to Docker Compose and CI.

## Steps
1. Emit + wiring → `Write outbox events in the same transaction as changes`
2. Relay with SKIP LOCKED → `Add outbox relay worker with row-level locking`
3. Retries, backoff, dead-letter → `Retry failed events with backoff and dead-letter them`
4. Email handlers → `Send invitation and assignment emails from the worker`
5. Guarantee tests → `Test outbox delivery guarantees`

## Acceptance criteria
- A rolled-back transaction leaves no outbox row (tested).
- Two concurrent workers process each event exactly once on the success path (tested).
- Stop worker → create invite → start worker → the email arrives in Mailpit (manual, recorded).
- An always-failing handler ends `dead` after 8 attempts (tested with a fake clock).

## Verification
```bash
cd backend && uv run pytest -q
```

## Notes to write
`docs/notes/008-outbox.md`: draw the dual-write problem; explain at-least-once delivery and why handlers must be idempotent.

## Completion record
- Status: Done
- Verification output: `uv run ruff format . && uv run ruff check . && uv run mypy app && uv run pytest -q` -> `104 passed in 34.39s`; live Compose `worker` + Mailpit test: stopping worker -> creating `invitation.created` outbox event (Mailpit total 0) -> starting worker -> Mailpit received email (`Subject: You're invited to join Study Assistant on TeamFlow`, `To: mailpit-check@example.com`, total 1) and outbox row marked `done`.
- Commits: `4572726` Write outbox events in the same transaction as changes; `edb6018` Add outbox relay worker with row-level locking; `15ffe20` Retry failed events with backoff and dead-letter them; `7761a0d` Send invitation and assignment emails from the worker; Test outbox delivery guarantees
- Known limitations: SMTP authentication (`SMTP_USERNAME`/`SMTP_PASSWORD`) is not configured yet (plain SMTP to Mailpit locally); email templates are simple text/HTML inline strings rather than Jinja templates.
