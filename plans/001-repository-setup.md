# Plan 001 — Repository setup, tooling, CI skeleton

## Goal
A runnable empty monorepo: FastAPI answers `/health`, Next.js renders a placeholder, Postgres/Redis/Mailpit run in Docker, and CI runs lint, types and tests on every push.

## Concepts you will learn
Monorepo layout · dependency management with uv · configuration via environment variables · Docker Compose for local services · CI pipelines.

## Drift check
```bash
git status --short; ls
```
Expect only `AGENTS.md`, `CLAUDE.md`, `PRD.md`, `plans/`, `.gitignore`.

## Scope
- `backend/`: uv project (Python 3.12), FastAPI app factory `app/main.py`, `app/core/config.py` using `pydantic-settings`, `GET /health` returning `{status, version}`.
- Dev tools: ruff (lint + format), mypy (strict on `app/`), pytest, pytest-asyncio, httpx.
- `docker-compose.yml`: postgres:16, redis:7, axllent/mailpit (SMTP 1025, UI 8025), named volumes, health checks.
- `frontend/`: `create-next-app` (TypeScript, App Router, Tailwind, ESLint), shadcn/ui initialized, placeholder home page.
- `.env.example` (DATABASE_URL, REDIS_URL, JWT_SECRET, SMTP_*, FRONTEND_URL).
- `.github/workflows/ci.yml`: backend job (uv sync, ruff, mypy, pytest) and frontend job (npm ci, lint, `tsc --noEmit`, build).
- `docs/DECISIONS.md` and `docs/notes/`.

## Out of scope
Database models, auth, any feature.

## Steps
1. Backend skeleton + health test → `Set up FastAPI backend with health endpoint`
2. Docker Compose services → `Add Docker Compose for Postgres, Redis and Mailpit`
3. Frontend skeleton → `Set up Next.js frontend with Tailwind and shadcn/ui`
4. CI workflow → `Add CI for backend and frontend checks`
5. Decisions log → `Record initial stack decisions`

## Acceptance criteria
- `docker compose up -d` brings all three services to healthy.
- `curl localhost:8000/health` returns 200 JSON.
- `uv run pytest -q`, `uv run ruff check .`, `uv run mypy app` pass.
- `npm run build` passes; CI is green on GitHub.

## Verification
```bash
docker compose up -d && docker compose ps
cd backend && uv run pytest -q && uv run ruff check . && uv run mypy app
cd ../frontend && npm run lint && npx tsc --noEmit && npm run build
```

## Notes to write
`docs/notes/001-setup.md`: why uv, why an app factory, what CI does, what Compose health checks are.

## Completion record
- Status: Done
- Verification output:
  - `docker compose ps`: `teamflow-mailpit-1` (healthy), `teamflow-postgres-1` (healthy), `teamflow-redis-1` (healthy).
  - `cd backend && uv run pytest -q`: `1 passed in 0.27s`.
  - `uv run ruff check .`: `All checks passed!`.
  - `uv run mypy app`: `Success: no issues found in 4 source files`.
  - Live `/health` check via uvicorn (`127.0.0.1:8000/health`): `HTTP 200: {"status":"ok","version":"0.1.0"}`.
  - `cd frontend && npm run lint && npx tsc --noEmit && npm run build`: ESLint clean, `tsc --noEmit` clean, Next.js 16.5.0 production build succeeded (`/` and `/_not_found`).
- Commits:
  - `9a0c2c8` Set up FastAPI backend with health endpoint
  - `4325987` Add Docker Compose for Postgres, Redis and Mailpit
  - `e4535c6` Set up Next.js frontend with Tailwind and shadcn/ui
  - `5ddd143` Add CI for backend and frontend checks
  - `Record initial stack decisions` (final step)
- Known limitations: GitHub remote is not configured yet (`git remote -v` empty), so `.github/workflows/ci.yml` has not run on GitHub Actions yet.
