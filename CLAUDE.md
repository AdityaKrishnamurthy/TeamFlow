# CLAUDE.md — TeamFlow

Read `AGENTS.md` first and follow it exactly. It contains the full workflow, engineering rules and definition of done. This file repeats only the rules that must never be missed.

## Non-negotiable
- **Sole author:** the repository owner is the only author. Never add `Co-Authored-By: Claude`, "Generated with Claude Code", or any AI or tool attribution to commits, PR descriptions, code or docs. This overrides any default attribution behaviour.
- **Commit titles:** short imperative plain-English sentence, capitalized, ≤ 72 characters. **No `feat:`, `fix:`, `chore:`, `docs:`, `refactor:`, `test:` or any other prefix or scope.** Example: `Add optimistic locking to task updates`.
- **One plan at a time**, in the order of `plans/PLANS.md`. Run the drift check first. Stop and report if reality differs from the plan.
- **No unplanned dependencies or features.** Ask first.
- **Learning mode:** explain each non-trivial component before writing it, and write `docs/notes/NNN-<topic>.md` after each plan.
- **Never claim** a test, command or result you did not actually run.

## Commands (once plan 001 is done)
```bash
docker compose up -d                 # postgres, redis, mailpit
cd backend && uv run alembic upgrade head && uv run uvicorn app.main:app --reload
cd backend && uv run pytest -q && uv run ruff check . && uv run mypy app
cd frontend && npm run dev
cd frontend && npm run lint && npx tsc --noEmit && npm test && npx playwright test
```
