# AGENTS.md — TeamFlow

## Mission
TeamFlow is a multi-tenant project tracker: users create projects, invite teammates, assign roles, and manage tasks on a live Kanban board. It is a portfolio project, so **the owner must be able to explain every table, query, middleware and design choice in an interview**. Correctness, clarity and measurable results matter more than feature count.

Source of truth: `PRD.md` (product and scope) → `plans/PLANS.md` (execution order) → the active plan.

## Workflow
1. Read `PRD.md`, then `plans/PLANS.md`, then the next plan whose status is `Ready`, in numerical order.
2. Run the plan's **drift check** before editing. If the repo does not match the plan's assumptions, stop and report the mismatch.
3. Work on **one plan at a time**. Follow its steps in order. If an expected result fails, stop and report; do not silently reinterpret the plan.
4. Do **not** add dependencies, services, features or infrastructure that the active plan does not name. If one is needed, explain why and ask first.
5. Run every verification command in the plan. Record the real output in the plan's completion record. Never claim tests or results that were not actually run.
6. Update the plan's status in `plans/PLANS.md` (`Ready` → `In progress` → `Done`/`Blocked`).
7. At the end of a plan, report: what was built, test results, commit titles, known limitations, next plan.

## Learning mode (required)
The owner is learning while building.
- Before writing a non-trivial piece (schema, auth flow, middleware, query, worker), explain in 3–6 plain sentences what it does and why this approach was chosen over the obvious alternative.
- After each plan, write `docs/notes/NNN-<topic>.md`: the concepts used, explained simply, plus 5 likely interview questions with short answers.
- Record every meaningful decision in `docs/DECISIONS.md` (date, decision, alternatives, reason).
- Prefer readable, conventional code over clever code.

## Engineering rules
- Backend: Python 3.12, FastAPI, SQLAlchemy 2.0 (async), Alembic, PostgreSQL 16, Redis 7, arq. Type hints everywhere; `ruff` and `mypy --strict` on `app/` must pass.
- Every schema change goes through an Alembic migration. Never edit an applied migration.
- Validate all input with Pydantic at the API boundary. Return errors as RFC 7807 `application/problem+json`.
- Authorization is enforced in the backend, in one place (the permission layer). Never rely on the frontend to hide actions.
- Write activity-log and outbox rows **in the same transaction** as the change they describe.
- Tests run against real Postgres and Redis via Testcontainers; no mocking the database.
- Frontend: Next.js (App Router) + TypeScript strict + Tailwind + shadcn/ui + TanStack Query. No `any`.
- Secrets live in `.env` (git-ignored). Keep `.env.example` with placeholders only. Never log tokens, passwords or full request bodies.

## Git commits
- **The repository owner is the only author.** Never add `Co-Authored-By`, `Signed-off-by`, "Generated with …", or any AI or tool attribution to commit messages, PR descriptions, code comments or docs. Do not change `git config user.name` / `user.email`.
- **Commit title:** a short imperative sentence in plain English, capitalized, at most 72 characters, no trailing period.
  - **No conventional-commit prefixes or scopes.** Never `feat:`, `fix:`, `chore:`, `docs:`, `refactor:`, `test:`, `style:`, `perf:`, `build:`, `ci:`, or `feat(api):`. No plan-number prefix in the title either.
  - Good: `Add refresh token rotation with reuse detection`
  - Good: `Index task search vector for faster full-text queries`
  - Bad: `feat(auth): add refresh tokens` · `fix: bug` · `003: auth`
- **Body (optional):** what changed and why, wrapped at 72 characters. You may reference the plan, e.g. `Plan 003, step 2`.
- One logical change per commit, and only after that step's verification passes. Never commit failing or unverified work.
- Before committing, inspect `git status` and `git diff`; stage specific files (no blind `git add -A`).
- Never amend, rebase, force-push, `reset --hard`, or delete branches unless the owner explicitly asks.
- Never commit `.env`, credentials, database dumps or generated build output.

## Definition of done
A plan is done only when all its acceptance criteria are met, its verification passes with recorded output, docs/notes are written, `.env.example` is current, no secrets are introduced, and its status is updated.

## Response style
Concise and specific. State trade-offs and uncertainty. Ask one focused question when a product decision is genuinely blocking; otherwise follow the documented defaults.
