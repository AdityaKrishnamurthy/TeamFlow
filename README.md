# TeamFlow

[![Live Demo](https://img.shields.io/badge/Live_Demo-TeamFlow-blue)](https://teamflow-ecru-phi.vercel.app)

**[Live app](https://teamflow-ecru-phi.vercel.app)** · **[API health](https://teamflow-api-6mwl.onrender.com/health)**

## Screenshots

**Landing page**

![TeamFlow: Landing page](docs/screenshots/overview.jpg)

**Kanban board populated with example tasks**

![TeamFlow: Kanban board populated with example tasks](docs/screenshots/detail.jpg)

## Try It Out

1. Create an account with your own email and a password of 10–128 characters.
2. Create a project such as **Portfolio Launch**, then add **Publish the landing page** as a task.
3. Move the task between board columns, change its priority, and try searching for it.
4. Sign out and sign back in to see your saved projects and tasks.

Accounts and project data persist in Neon Postgres. The frontend runs on Vercel;
the API runs on Render Free with Upstash Redis. The free API can sleep after
inactivity, so the first request may take about a minute. Email delivery is not
configured for this deployment. Browsers that block third-party cookies may
require signing in again after a reload because the frontend and API use
different sites.

Multi-tenant collaborative Kanban project tracker built with **FastAPI**, **SQLAlchemy 2.0 (async)**, **PostgreSQL 16**, **Redis 7**, **arq**, and **Next.js (App Router)**. Every architectural choice—transactional outbox delivery, optimistic `ETag`/`If-Match` concurrency, Redis Pub/Sub horizontal WebSockets, Lua token-bucket rate limiting, and indexed keyset pagination—is backed by automated integration tests and real-dataset benchmarks.

## Architecture

```mermaid
flowchart LR
  Browser["Next.js App Router + dnd-kit + TanStack Query"]
  API["FastAPI API (4 Uvicorn workers)"]
  PG["PostgreSQL 16 (Data + Outbox + GIN FTS)"]
  Redis["Redis 7 (Rate Limits, Presence, Pub/Sub)"]
  Worker["arq Outbox Worker (SKIP LOCKED)"]
  Mail["SMTP / Mailpit"]

  Browser -- "REST + Idempotency-Key + If-Match" --> API
  Browser <-- "WebSocket /projects/id/ws" --> API
  API -- "SQLAlchemy Async + Outbox INSERT" --> PG
  API <-- "Lua Token Bucket + Presence + Pub/Sub" --> Redis
  Worker -- "SELECT FOR UPDATE SKIP LOCKED" --> PG
  Worker -- "Publish board.changed" --> Redis
  Worker -- "Invitation & Assignee Emails" --> Mail
```

## Core Engineering Highlights

- **Central RBAC Permission Layer (`app/permissions.py`):** Four roles (`owner`, `admin`, `member`, `viewer`) enforced in one authorization layer across REST endpoints and pre-accept WebSocket handshakes (`4401` invalid JWT, `4403` unauthorized, `404` on non-member REST queries to prevent tenant ID enumeration).
- **Optimistic Concurrency & Fractional Positioning (`app/services/tasks.py`):** Conditional `UPDATE ... WHERE version = :v` using HTTP `ETag` / `If-Match` headers returns `409 Conflict` with the authoritative `current` task payload. Drag-and-drop moves compute `NUMERIC(20,10)` fractional midpoints with automatic column-locked renormalization when gaps narrow below `1e-6`.
- **Transactional Outbox + Idempotent Worker (`app/outbox.py`, `app/worker.py`):** Activity logs and `outbox_events` commit atomically inside the same Postgres transaction as mutations; `arq` workers claim rows using `SELECT ... FOR UPDATE SKIP LOCKED`, deduplicate via Redis, retry with capped exponential backoff (`8` attempts -> dead-letter queue), and deliver SMTP emails + Redis `project:{id}` Pub/Sub events.
- **API Hardening (`app/core/`):** Pure ASGI middleware enforcing validated `X-Request-ID`, single-line `structlog` JSON access logs (zero tokens/passwords/bodies), RFC 7807 `application/problem+json` error payloads, atomic Redis Lua token buckets (`10/min` auth IP, `120/min` user writes, `600/min` user reads), 24-hour `Idempotency-Key` replay/409/422 protection, `/metrics` Prometheus exposition, 1 MiB body limit, security headers, and strict CORS.
- **Full-Stack Testing & Quality Gates:** Real Postgres + Redis integration suite via Testcontainers (`122 passed`, **93.12%** coverage), Vitest + RTL client state tests (`8 passed`), two-browser-context Playwright E2E + `@axe-core/playwright` WCAG 2 AA checks (`10/10` consecutive passes), and Lighthouse CI (`>= 0.95` performance & `1.00` accessibility on `/`, `/login`, `/register`).

## Measured Performance (`200,000` Tasks, `500,000` Comments)

### PostgreSQL Query Benchmarks (`docs/perf.md`)

| Workload (50k-task project / 200k DB) | Before | After | Improvement |
|---|---:|---:|---:|
| Full-text search (`q='running'`) | `54.54 ms` (`ILIKE`) | **`4.69 ms`** (GIN `tsvector`) | **11.6x faster** |
| Priority filter (`priority='urgent'`) | `7.60 ms` | **`0.66 ms`** (composite B-tree) | **11.5x faster** |
| Page 500 pagination (`row 10,000`) | `17.65 ms` (`OFFSET`) | **`0.63 ms`** (keyset cursor) | **28.0x faster** |
| Board page hydration (`50` cards) | `67.65 ms` (`91` SQL) | **`3.44 ms`** (`3` SQL) | **19.7x faster** |

### Local `k6` Load Test (`50` VUs, `30 s`, Mixed Read/Search/Write)

| Configuration | Throughput | Error Rate | p50 | p95 | p99 |
|---|---:|---:|---:|---:|---:|
| Baseline (`1` Uvicorn worker, uncached Lua script) | `123.11 req/s` | `0.00%` | `177.29 ms` | `370.60 ms` | — |
| Tuned (`4` Uvicorn workers, `--no-access-log`, cached Lua script) | **`326.20 req/s`** | `0.00%` | **`28.80 ms`** | **`89.47 ms`** | `138.51 ms` |

## Local Development

### Prerequisites
- Python 3.12 + [`uv`](https://docs.astral.sh/uv/)
- Node.js 24+ and npm
- Docker Desktop (for PostgreSQL 16, Redis 7, Mailpit, and Testcontainers)

### 1. Start Infrastructure & API

```bash
cp .env.example .env
cp frontend/.env.example frontend/.env.local
docker compose up -d --build
```

- API + Swagger docs: `http://localhost:8000/docs`
- Mailpit web UI (invitation & assignment emails): `http://localhost:8025`
- Optional curated demo workspace (`demo@teamflow.app` / `DemoPassword123!`):
  ```bash
  cd backend && uv run python scripts/reset_demo.py
  ```

### 2. Start Frontend

```bash
cd frontend
npm install
npm run gen:api   # Regenerate src/lib/api/schema.d.ts from FastAPI OpenAPI
npm run dev       # http://localhost:3000
```

### 3. Run Quality & Test Suites

```bash
# Backend lint, strict typing, and Testcontainers integration suite (>= 85% coverage)
cd backend
uv run ruff check .
uv run ruff format --check .
uv run mypy app
uv run pytest --cov=app --cov-fail-under=85 -q

# Frontend checks, Vitest, Playwright 2-context E2E + Axe, and Lighthouse CI
cd frontend
npm run typecheck
npm run lint
npm test
npm run build
npx playwright test
npm run lhci
```

### 4. Seed 200k Tasks & Run `k6` Load Test

```bash
cd backend && uv run python scripts/seed_large.py
docker run --rm --network teamflow_default -v "${PWD}/loadtest:/scripts" grafana/k6 run /scripts/board.js
```

## Documentation & Architecture Notes

- Product Requirements: [PRD.md](PRD.md)
- Decision Log: [docs/DECISIONS.md](docs/DECISIONS.md)
- Benchmarks & Query Plans: [docs/perf.md](docs/perf.md)
- Cloud Deployment Guide (Neon / Upstash / Render / Vercel): [docs/deploy.md](docs/deploy.md)
- Implementation Learning Notes: `docs/notes/001-setup.md` through `docs/notes/014-deploy-and-load.md`
