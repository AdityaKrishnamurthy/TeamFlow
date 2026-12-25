<div align="center">

# TeamFlow

**Multi-tenant collaborative Kanban workspace built for real-time teams.**

<p>
  <img src="https://img.shields.io/badge/Next.js-161b22?style=flat-square&logo=nextdotjs&logoColor=ffffff" alt="Next.js" />
  <img src="https://img.shields.io/badge/FastAPI-161b22?style=flat-square&logo=fastapi&logoColor=009688" alt="FastAPI" />
  <img src="https://img.shields.io/badge/PostgreSQL%2016-161b22?style=flat-square&logo=postgresql&logoColor=4169E1" alt="PostgreSQL 16" />
  <img src="https://img.shields.io/badge/Redis%207-161b22?style=flat-square&logo=redis&logoColor=DC382D" alt="Redis 7" />
  <img src="https://img.shields.io/badge/TypeScript-161b22?style=flat-square&logo=typescript&logoColor=3178C6" alt="TypeScript" />
  <img src="https://img.shields.io/badge/Docker-161b22?style=flat-square&logo=docker&logoColor=2496ED" alt="Docker" />
</p>

</div>

---

## Preview

<p align="center">
  <img src="docs/screenshots/detail.jpg" alt="TeamFlow Kanban board" width="100%" />
</p>
<p align="center"><sub>Collaborative Kanban board with live presence, priority filters, and keyboard shortcuts</sub></p>

<details>
  <summary>View landing page screenshot</summary>
  <br />
  <img src="docs/screenshots/overview.jpg" alt="TeamFlow landing page" width="100%" />
</details>

---

## What It Does

TeamFlow combines a responsive drag-and-drop Kanban board with production-grade backend primitives—optimistic concurrency, transactional outbox delivery, Redis Pub/Sub WebSockets, role-based access control, and indexed keyset pagination—all verified against real PostgreSQL and Redis instances.

| Area | Implementation |
| :--- | :--- |
| **Access Control** | Four roles (`owner`, `admin`, `member`, `viewer`) enforced in one central RBAC layer (`app/permissions.py`) across REST endpoints and pre-accept WebSocket handshakes. |
| **Concurrency & Ordering** | Optimistic locking via HTTP `ETag` / `If-Match` (`409 Conflict` with authoritative task state) and `NUMERIC(20,10)` fractional positioning with automatic column renormalization. |
| **Reliable Events** | Activity logs and `outbox_events` commit atomically in Postgres; `arq` workers claim rows via `SKIP LOCKED`, deduplicate in Redis, retry with exponential backoff, and fan out updates over Pub/Sub. |
| **API Hardening** | RFC 7807 `application/problem+json` errors, Lua token-bucket rate limits, 24h `Idempotency-Key` replay protection, structured JSON logs, Prometheus `/metrics`, and same-origin `HttpOnly` refresh cookies. |
| **Testing & Quality** | Testcontainers Postgres + Redis integration suite (`122` tests, **93.1%** coverage), Vitest client tests, multi-context Playwright E2E + Axe WCAG 2 AA checks, and Lighthouse CI. |

---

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

---

## Measured Performance

Benchmarked on **200,000 tasks** and **500,000 comments** ([full query plans](docs/perf.md)):

### PostgreSQL Queries (50k-task project / 200k DB)

| Workload | Before | After | Speedup |
| :--- | :---: | :---: | :---: |
| Full-text search (`q='running'`) | `54.54 ms` | **`4.69 ms`** *(GIN `tsvector`)* | **11.6×** |
| Priority filter (`priority='urgent'`) | `7.60 ms` | **`0.66 ms`** *(composite B-tree)* | **11.5×** |
| Page 500 pagination (`row 10,000`) | `17.65 ms` | **`0.63 ms`** *(keyset cursor)* | **28.0×** |
| Board hydration (`50` cards) | `67.65 ms` (`91` SQL) | **`3.44 ms`** (`3` SQL) | **19.7×** |

### Local `k6` Load Test (`50` VUs · `30 s` Mixed Read / Search / Write)

| Configuration | Throughput | Error Rate | p50 | p95 | p99 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Baseline (`1` worker, uncached Lua) | `123.11 req/s` | `0.00%` | `177.29 ms` | `370.60 ms` | — |
| Tuned (`4` workers, cached Lua) | **`326.20 req/s`** | `0.00%` | **`28.80 ms`** | **`89.47 ms`** | `138.51 ms` |

---

## Local Setup

**Prerequisites:** Python 3.12 + [`uv`](https://docs.astral.sh/uv/), Node.js 24+, and Docker Desktop.

### 1. Infrastructure & API

```bash
cp .env.example .env
cp frontend/.env.example frontend/.env.local
docker compose up -d --build
```

- API docs: `http://localhost:8000/docs`
- Mailpit UI: `http://localhost:8025`
- Optional demo seed (`demo@teamflow.app` / `DemoPassword123!`):
  ```bash
  cd backend && uv run python scripts/reset_demo.py
  ```

### 2. Frontend

```bash
cd frontend
npm install
npm run gen:api   # Regenerate OpenAPI TypeScript types
npm run dev       # http://localhost:3000
```

### 3. Tests & Benchmarks

```bash
# Backend lint, typing, and Testcontainers integration tests
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy app
uv run pytest --cov=app --cov-fail-under=85 -q

# Frontend checks, unit tests, E2E + Axe, and Lighthouse CI
cd frontend
npm run typecheck && npm run lint && npm test && npm run build
npx playwright test && npm run lhci

# Optional: seed 200k tasks and run k6 load test
cd backend && uv run python scripts/seed_large.py
docker run --rm --network teamflow_default -v "${PWD}/loadtest:/scripts" grafana/k6 run /scripts/board.js
```
