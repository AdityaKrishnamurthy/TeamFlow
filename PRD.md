# PRD — TeamFlow

## One-liner
A multi-tenant project tracker (a small Linear/Jira) with role-based access, a live Kanban board, and a backend built to production standards: tested against real databases, load-tested, and deployed.

## Why this project exists
The owner's resume needs one backend project that is **clearly their own** and that shows backend fundamentals (relational design, auth, authorization, SQL performance) **plus** engineering depth (concurrency control, reliable background processing, real-time updates, measured performance). A plain CRUD task manager is too common; the upgrades below are what make it stand out.

## Users and story
- Aditya registers and creates a project called "Study Assistant".
- He invites Abhiram by email. Abhiram accepts and becomes a `member`.
- Both create tasks, assign them and comment. Abhiram drags a task to "Done", and Aditya's board updates instantly.
- If both edit the same task at once, the second save gets a clear conflict message instead of silently overwriting.
- Aditya sees an activity feed of everything that happened in the project.

## Roles (per project)
| Action | owner | admin | member | viewer |
|---|---|---|---|---|
| View project, tasks, comments | ✓ | ✓ | ✓ | ✓ |
| Create / edit / move tasks, comment | ✓ | ✓ | ✓ | — |
| Delete any task / comment | ✓ | ✓ | — | — |
| Delete own comment | ✓ | ✓ | ✓ | — |
| Invite / remove members, change roles (below own) | ✓ | ✓ | — | — |
| Rename / delete project, transfer ownership | ✓ | — | — | — |

## Features
**Foundation**
- Registration, login, profile; Argon2 password hashing
- Projects (CRUD), memberships, invitations (email link, expiring, single-use)
- Tasks: title, description, status (`todo`/`in_progress`/`in_review`/`done`), priority, assignee, due date, position on board
- Comments on tasks; activity log per project
- Search, filtering, sorting, pagination
- Validation, consistent error format, OpenAPI docs, tests

**Engineering upgrades (the differentiators)**
- Short-lived access JWT + **rotating refresh tokens with reuse detection**; logout revokes
- **Central permission layer** enforcing the role matrix above, with one test per role × action
- **Optimistic concurrency** on tasks (`version` column, `If-Match` header → `409 Conflict`)
- **Postgres full-text search** (`tsvector` + GIN) and **keyset (cursor) pagination**, with measured before/after query plans
- **Transactional outbox** + arq worker for invitation emails and notifications, with retries, backoff and a dead-letter state
- **WebSockets + Redis pub/sub** for live board updates and presence, working across multiple API instances
- **Redis rate limiting** and **idempotency keys** on create endpoints
- Structured JSON logs with request IDs; Prometheus `/metrics`
- **k6 load test** with published throughput and p95 latency

**Frontend**
- Next.js board with drag-and-drop, optimistic updates with rollback, conflict UI, live updates, presence, URL-synced filters, keyboard shortcuts, accessible drag-and-drop
- Playwright end-to-end tests; Lighthouse ≥ 95 (performance and accessibility) on the board

## Stack
| Layer | Choice |
|---|---|
| API | Python 3.12, FastAPI, Pydantic v2, uv |
| Data | PostgreSQL 16, SQLAlchemy 2.0 async (asyncpg), Alembic |
| Cache / queue / pub-sub | Redis 7, arq |
| Email (dev) | Mailpit (SMTP sink in Docker) |
| Tests | pytest, httpx, Testcontainers, coverage; k6 |
| Quality | ruff, mypy, GitHub Actions |
| Frontend | Next.js (App Router), TypeScript, Tailwind CSS, shadcn/ui, TanStack Query, dnd-kit, Vitest, React Testing Library, Playwright |
| Deploy | Render (API + worker), Neon (Postgres), Upstash (Redis), Vercel (frontend) |

## Out of scope (v1)
OAuth/social login, file attachments, sprints/epics, billing, mobile app, real email provider in production (prod may log emails or use a free provider only if the owner adds a key).

## Success criteria (what goes on the resume)
- Live URL with a demo account
- Backend test coverage ≥ 85%, all tests on real Postgres/Redis, green CI
- A measured search speed-up from indexing (EXPLAIN ANALYZE)
- k6 numbers: sustained requests/second at p95 under a stated latency
- README with architecture diagram, design decisions and how to run
