# Architecture and Engineering Decisions — TeamFlow

## 2026-12-07 — Monorepo layout with separate backend and frontend toolchains
- **Decision:** Keep `backend/` (Python 3.12 + `uv`) and `frontend/` (Next.js App Router + `npm`) in a single repository with root-level `docker-compose.yml` and `.github/workflows/ci.yml`.
- **Alternatives considered:** Separate repositories for API and UI; Turborepo/pnpm workspace wrapping Python via custom scripts.
- **Reason:** A single repository keeps database migrations, OpenAPI schema types, and end-to-end tests synchronized in atomic commits, while keeping each language's native toolchain (`uv` and `npm`) simple and standard.

## 2026-12-07 — Use `uv` for Python dependency and environment management
- **Decision:** Manage Python 3.12, `pyproject.toml`, `uv.lock`, and `.venv` with `uv`.
- **Alternatives considered:** `pip` + `requirements.txt`, `poetry`.
- **Reason:** `uv` pins Python 3.12 deterministically via `.python-version`, resolves and installs packages orders of magnitude faster than `pip`/`poetry`, and keeps lockfile reproducibility (`uv sync --frozen`) in CI.

## 2026-12-07 — FastAPI application factory (`create_app`) with `pydantic-settings`
- **Decision:** Expose `create_app(settings: Settings | None = None) -> FastAPI` in `app/main.py` alongside a default `app` instance, reading configuration via `pydantic-settings`.
- **Alternatives considered:** Constructing a single module-level `FastAPI()` singleton that reads `os.environ` directly.
- **Reason:** Injecting `Settings` into `create_app()` allows tests to construct isolated app instances with custom test configs without mutating global environment variables, while `pydantic-settings` validates required configuration at startup.

## 2026-12-07 — Local service stack in Docker Compose with health checks
- **Decision:** Run PostgreSQL 16, Redis 7, and Mailpit (`axllent/mailpit`) in `docker-compose.yml` with named volumes and explicit `healthcheck` probes.
- **Alternatives considered:** Installing Postgres/Redis natively on the host OS or omitting health checks.
- **Reason:** Containers ensure parity with CI and production versions (Postgres 16, Redis 7), named volumes persist local dev data across restarts, and health checks ensure dependent commands wait until services actually accept connections rather than merely starting their processes.

## 2026-12-07 — Next.js App Router with Tailwind CSS and shadcn/ui (Base UI)
- **Decision:** Scaffold `frontend/` with Next.js App Router, strict TypeScript, Tailwind CSS v4, and shadcn/ui (`base-nova` preset).
- **Alternatives considered:** Vite + React Router, or hand-rolled CSS components.
- **Reason:** App Router integrates routing, server/client boundaries, and production builds cleanly, while shadcn/ui copies accessible primitives into `src/components/ui` for full control over styling and React 19 compatibility.

## 2026-12-07 — Enforce case-insensitive email uniqueness and pending-invite uniqueness in PostgreSQL
- **Decision:** Use a functional unique index `uq_users_email_lower` on `lower(email)` and a partial unique index `uq_invitations_pending_project_email` on `(project_id, lower(email)) WHERE accepted_at IS NULL`.
- **Alternatives considered:** Plain `UNIQUE(email)` relying solely on application-level `.lower()`; storing a `status` column on invitations without a partial unique index.
- **Reason:** Functional and partial indexes enforce invariants directly in Postgres under concurrent writes while still allowing users who left a project to be re-invited later.

## 2026-12-07 — Test isolation via Testcontainers Postgres + per-test savepoint rollback
- **Decision:** Start one PostgreSQL 16 container per pytest session, apply Alembic migrations once, and wrap each test's `AsyncSession` in an outer transaction rolled back via `join_transaction_mode="create_savepoint"`.
- **Alternatives considered:** SQLite in-memory tests, or truncating all tables after every test.
- **Reason:** SQLite diverges from Postgres (`JSONB`, partial indexes, `tsvector`, `SKIP LOCKED`), while per-test rollback avoids the overhead of recreating or truncating tables between tests.

## 2026-12-07 — Argon2id password hashing and rotating SHA-256 refresh tokens in httpOnly cookies
- **Decision:** Hash passwords with Argon2id (offloaded via `asyncio.to_thread`), issue 15-minute HS256 JWT access tokens in JSON responses, and store SHA-256 hashes of 256-bit refresh tokens with `family_id` rotation and reuse revocation in `HttpOnly`, `Secure`, `SameSite=Lax` cookies scoped to `/auth`.
- **Alternatives considered:** Long-lived JWTs without refresh tokens, storing refresh tokens in `localStorage`, or plain single-row refresh token deletion without `family_id`.
- **Reason:** Short-lived JWTs bound exposure without adding per-request DB state; `HttpOnly` cookies block XSS token theft; `family_id` rotation detects replay of stolen refresh tokens and revokes the entire session family.

## 2026-12-07 — Failed-login throttling keyed by IP + email hash in Redis
- **Decision:** Limit failed logins to 5 attempts per 300-second fixed window per `(client_ip, sha256(email)[:16])` in Redis, returning `429` with `Retry-After` and clearing the counter on successful login.
- **Alternatives considered:** Blocking solely by email (allows account-lockout DoS) or solely by IP (blocks shared NAT users).
- **Reason:** Scoping by IP + email stops targeted brute-force attacks from an origin without locking out legitimate users on other networks, and hashing the email keeps PII out of Redis keys.

## 2026-12-07 — Central RBAC dependency (`require(Action)`) returning 404 to non-members
- **Decision:** Enforce all project authorization in `app/permissions.py` via `Action`, `ROLE_PERMISSIONS`, rank helpers (`can_manage_role`, `can_assign_role`), and `require(action)`, returning `404` when the caller is not a member and `403` when their role lacks `action`.
- **Alternatives considered:** Inline `if role in (...)` checks inside route handlers; returning `403` to non-members.
- **Reason:** A single permission layer eliminates authorization drift and keeps `app/api/` free of inline role comparisons, while returning `404` to non-members prevents tenant ID enumeration.

## 2026-12-07 — Single-use hashed invitations serialized with `SELECT ... FOR UPDATE`
- **Decision:** Store SHA-256 hashes of 32-byte URL-safe invitation tokens, delete pending rows on revoke so emails can be re-invited, and serialize `POST /invitations/{token}/accept` with `SELECT ... FOR UPDATE` plus email matching and `(project_id, user_id)` uniqueness.
- **Alternatives considered:** Storing plaintext tokens; handling double-accept solely in Python memory; leaving revoked rows with `accepted_at IS NULL`.
- **Reason:** Hashing protects leaked DB snapshots, `FOR UPDATE` + composite PK prevents concurrent double-accept races, and deleting revoked invites keeps the `WHERE accepted_at IS NULL` partial unique index clean for re-invites.

## 2026-12-07 — Optimistic concurrency with `ETag`/`If-Match` and fractional board positions
- **Decision:** Return `ETag: "<version>"` on task endpoints, require `If-Match` on `PATCH` and `/move` (`428` if missing, `409` with `current` task on version mismatch via conditional `UPDATE ... WHERE version = :v`), and compute `Decimal` midpoints with column-locked renormalization when gaps fall to `<= 1e-6`.
- **Alternatives considered:** Last-write-wins overwrites; integer positions shifted on every move.
- **Reason:** Conditional `UPDATE` prevents lost updates without holding cross-request DB locks, and fractional positioning keeps normal drags to a single-row update while bounding decimal growth.

## 2026-12-07 — Generated `tsvector` + GIN full-text search and base64 keyset cursors
- **Decision:** Index tasks with a stored generated `search_vector` (`title` weighted `A`, `description` weighted `B`) + GIN index queried via `websearch_to_tsquery`, add composite B-tree indexes for `(project_id, created_at DESC, id DESC)`, `(project_id, priority, position, id)`, and `(project_id, assignee_id, created_at DESC, id DESC)`, replace `OFFSET` with opaque base64 keyset cursors across tasks/comments/activity, and batch-load assignees (`selectinload`) + comment counts (`GROUP BY`).
- **Alternatives considered:** `ILIKE '%...%'` with `OFFSET`; pg_trgm only; correlated subqueries per row.
- **Reason:** Measured on 200k seeded tasks: GIN + composite indexes + keyset cursors + batched hydration cut search p50 from 54.54 ms to 4.69 ms, deep page 500 p50 from 17.65 ms to 0.63 ms (matching page 1), and board queries from 91 SQL statements to constant O(1).

## 2026-12-07 — Transactional outbox with arq worker (`SKIP LOCKED`), 8-attempt backoff, and stdlib SMTP
- **Decision:** Insert `outbox_events` in the caller's Postgres transaction via `emit()`, relay batches every 1 s in `arq` using `SELECT ... FOR UPDATE SKIP LOCKED` and Redis `outbox:handled:{id}` idempotency markers, retry failures with `min(2^attempts, 300)s + jitter` up to 8 attempts before `dead`, and deliver SMTP via `smtplib.SMTP` in `asyncio.to_thread`.
- **Alternatives considered:** FastAPI `BackgroundTasks`; direct Redis/SMTP calls inside request handlers; adding an extra async SMTP library.
- **Reason:** `BackgroundTasks` loses work on crash/restart and dual-writes risk phantom emails on rollback; `SKIP LOCKED` allows safe multi-worker scaling; stdlib `smtplib` keeps dependencies minimal while handling Mailpit cleanly.

## 2026-12-07 — Pre-accept WS auth, one Redis Pub/Sub task per room, and bounded per-client queues
- **Decision:** Validate JWT + `Action.PROJECT_VIEW` with a short-lived DB session closed *before* `websocket.accept()` (closing with `4401` / `4403` on failure), ref-count one Redis Pub/Sub subscription (`project:{id}`) per active room per instance, use bounded `asyncio.Queue(maxsize=64)` per connection dropping saturated slow consumers (`1008`), and track Redis presence via `EX 30` keys refreshed on 20 s heartbeats + `presence:conns` per-tab refcounting.
- **Alternatives considered:** Holding `Depends(get_db)` open for the WebSocket lifetime; one Redis subscription per connection; unbounded outbound queues or in-process-only broadcast dicts.
- **Reason:** Releasing the DB session pre-accept prevents connection pool starvation, shared room listeners cap Redis pub/sub sockets at O(active projects), bounded queues prevent slow clients from blocking rooms, and Redis Pub/Sub scales WebSocket fan-out horizontally across instances.

## 2026-12-07 — Pure ASGI hardening stack: Lua token buckets, hybrid idempotency lock, structlog & Prometheus
- **Decision:** Build `RequestIDMiddleware`, `RequestLoggingMiddleware` (`structlog`), `CORSMiddleware` (strict `FRONTEND_URL`), `SecurityHeadersMiddleware`, `BodySizeLimitMiddleware` (`1 MiB` checking both `Content-Length` and chunked `receive` bytes via `_BodyTooLargeError(BaseException)`), `RateLimitMiddleware` (atomic Redis Lua token buckets: 10/min auth IP, 120/min write, 600/min read), `execute_idempotent` (`idempotency_keys` 24 h Postgres table + Redis `SET NX` in-flight guard), and `/metrics` (`prometheus-client` computing live `teamflow_outbox_backlog` from DB and bounded route-template labels).
- **Alternatives considered:** Starlette `BaseHTTPMiddleware`; `slowapi` wrapper library; naive Redis `INCR` fixed windows; logging full URL paths in Prometheus labels.
- **Reason:** Pure ASGI middleware avoids `BaseHTTPMiddleware` streaming/contextvars pitfalls and lets chunked `413` abort cleanly before route parsing; Lua token buckets allow bursts smoothly without fixed-window boundary spikes; route templates prevent metric cardinality blowup.

## 2026-12-07 — In-memory JWT closure, single-flight `/auth/refresh`, and build-time OpenAPI codegen
- **Decision:** Keep the access token in a closure inside `createApiClient` paired with a single shared `refreshPromise` on concurrent `401`s, attach per-attempt `Idempotency-Key` headers on create calls, use React 19 `useSyncExternalStore` for theme sync, and generate `src/lib/api/schema.d.ts` directly from `backend/scripts/export_openapi.py` via `openapi-typescript`.
- **Alternatives considered:** Storing JWTs in `localStorage`; independent refresh calls per failing query; manually duplicated TypeScript interfaces.
- **Reason:** In-memory storage mitigates XSS token theft; single-flight refresh prevents refresh-token-rotation reuse false positives across parallel queries; build-time codegen keeps frontend types locked to FastAPI schemas without requiring a live backend container.

## 2026-12-07 — Pure board reconciliation, monotonic version WS dedupe, and separate keyboard drag handle
- **Decision:** Keep fractional position sorting (`compareDecimalPosition`), optimistic move neighbor calculation, and WS event deduplication (`event.version <= existing.version`) as pure functions in `lib/board/board-state.ts`, wire URL-synced filters (`?q=&assignee=&priority=&task=`) with `useInfiniteQuery` cursor pagination, separate pointer card drag (6 px threshold) from the keyboard drag grip button, and remount `<TaskEditForm>` by `(task.id, task.version)` while preserving drafts during 409 conflict banners.
- **Alternatives considered:** Inline React state mutation on board events; numeric float `position` comparisons; overwriting form inputs on 409; storing task search filters solely in component state.
- **Reason:** Pure state functions are straightforward to unit-test in Vitest; monotonic version gating prevents own-echo flicker cleanly across single and multi-tab sessions; URL query state makes filtered boards and task email deep links bookmarkable.

## 2026-12-07 — Layered test gates (93% pytest coverage, Vitest, 10x Playwright+Axe, LHCI >= 0.95)
- **Decision:** Enforce `--cov-fail-under=85` on backend Testcontainers runs, run Vitest + RTL unit tests on frontend auth/board state, run two-context Playwright E2E + `@axe-core/playwright` WCAG checks against the Compose stack with traces archived on CI failure, switch muted-surface badges/avatars to `text-foreground` for >= 4.5:1 contrast, and keep `/login` + `/register` forms outside `<Suspense>` skeletons so SSR paints the LCP card directly.
- **Alternatives considered:** Mocking Postgres/Redis in unit tests; wrapping full auth pages in `<Suspense>` skeletons; leaving default muted-on-muted badge contrast unfixed.
- **Reason:** Testcontainers + 2-context E2E catch real SQL/WS/mail/drag-and-drop regressions with zero flakes across 10 consecutive runs, Axe prevented subtle WCAG AA contrast regressions, and SSR-first auth cards improved Lighthouse LCP from ~3.7 s to ~760 ms.

## 2026-12-07 — Multi-worker Uvicorn + WeakKeyDictionary Lua caching and `@teamflow.app` demo domain
- **Decision:** Cache compiled Redis `AsyncScript` handles in `WeakKeyDictionary[Redis, Any]`, configure Docker/Render API runtime for `--workers 4 --no-access-log`, switch demo/seed domains from `.local` to `.app`, and define declarative cloud configs in `render.yaml`, `frontend/vercel.json`, `backend/scripts/reset_demo.py`, and `docs/deploy.md`.
- **Alternatives considered:** Keeping a single Uvicorn worker; caching `AsyncScript` globally across clients; leaving `.local` test emails that `email-validator` rejects.
- **Reason:** Scaling to 4 stateless workers + cached Lua scripts raised 50-VU `k6` throughput 2.65x (`123.1 -> 326.2 req/s`) and cut `p95` 4.14x (`370.60 ms -> 89.47 ms`); `WeakKeyDictionary` avoids leaking closed test Redis clients; `.app` passes strict RFC email validation cleanly.







# December 22, 2026 — Neon connection compatibility

Retain SQLAlchemy/asyncpg rather than introducing a frontend database driver.
Adapt Neon's standard URLs centrally, use `DATABASE_URL_UNPOOLED` for migrations,
and validate TLS with Python's system trust store. This preserves the existing
backend authorization layer and avoids manual edits to pulled credentials.

