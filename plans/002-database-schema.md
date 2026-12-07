# Plan 002 — Database schema and migrations

## Goal
Design and migrate the full relational schema with correct keys, constraints and indexes, plus async session handling and a real-Postgres test fixture.

## Concepts you will learn
Normalization · primary/foreign keys · `ON DELETE` behaviour · many-to-many via a join table · enums · unique and partial indexes · migrations · async SQLAlchemy sessions · Testcontainers.

## Drift check
```bash
git log --oneline -5; docker compose ps; cd backend && uv run pytest -q
```

## Scope
Tables (UUID primary keys, `created_at`/`updated_at` timestamptz):

| Table | Key columns and constraints |
|---|---|
| `users` | email (unique, case-insensitive), name, password_hash |
| `refresh_tokens` | user_id FK, token_hash unique, family_id, expires_at, revoked_at, replaced_by |
| `projects` | name, description, owner_id FK users |
| `project_members` | (project_id, user_id) composite PK, role enum(owner, admin, member, viewer) |
| `invitations` | project_id FK, email, role, token_hash unique, invited_by, expires_at, accepted_at; partial unique index (project_id, email) where accepted_at is null |
| `tasks` | project_id FK (cascade), title, description, status enum, priority enum, assignee_id FK nullable (set null), due_date, position numeric, version int default 1, created_by |
| `comments` | task_id FK (cascade), author_id FK, body, edited_at |
| `activity_logs` | project_id, actor_id, entity_type, entity_id, action, metadata jsonb |
| `outbox_events` | event_type, payload jsonb, status enum(pending, processing, done, dead), attempts, next_attempt_at, last_error |
| `idempotency_keys` | user_id, key, request_hash, response_status, response_body jsonb, expires_at; unique (user_id, key) |

Indexes: `tasks(project_id, status, position)`, `tasks(assignee_id)`, `comments(task_id, created_at)`, `activity_logs(project_id, created_at desc)`, `outbox_events(status, next_attempt_at)`. The search index is added in plan 007 on purpose, so you can measure its effect.

Also: `app/db/session.py` (async engine + session dependency), Alembic configured for async, and `tests/conftest.py` that starts Postgres via Testcontainers, migrates once per session, and wraps each test in a rolled-back transaction.

## Out of scope
API endpoints.

## Steps
1. Async engine, session dependency, Alembic → `Configure async SQLAlchemy and Alembic`
2. Core models + migration → `Add initial schema for users, projects, tasks and comments`
3. Remaining tables → `Add schema for invitations, activity, outbox and idempotency`
4. Testcontainers fixtures + round-trip test → `Run tests against a real Postgres with Testcontainers`
5. ER diagram in `docs/schema.md` (Mermaid) → `Document the database schema`

## Acceptance criteria
- `alembic upgrade head`, `downgrade base`, `upgrade head` all succeed on a fresh DB.
- Deleting a project cascades to tasks and comments; deleting an assignee sets `assignee_id` null (tested).
- Duplicate membership or duplicate pending invite fails at the database level (tested).

## Verification
```bash
cd backend && uv run alembic upgrade head && uv run alembic downgrade base && uv run alembic upgrade head
uv run pytest -q && uv run mypy app
```

## Notes to write
`docs/notes/002-schema.md`: why UUIDs, why a join table for members, what each `ON DELETE` choice means, why `version` exists, why tests use real Postgres.

## Completion record
- Status: In progress
- Verification output:
- Commits:
- Known limitations:
