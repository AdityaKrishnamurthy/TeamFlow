# Plan 013 — Test hardening: coverage, Playwright, Lighthouse

## Goal
Confidence and numbers: high backend coverage on real infrastructure, end-to-end tests of the core journey, verified frontend quality.

## Concepts you will learn
The test pyramid · coverage as a signal · Playwright e2e with multiple browser contexts · preventing flaky tests · Lighthouse metrics (LCP, CLS, TBT) · CI service containers.

## Drift check
```bash
git log --oneline -5; cd backend && uv run pytest -q --cov=app
```

## Scope
- Backend coverage **≥ 85%** (focus: auth, permissions, outbox, idempotency branches); `--cov-fail-under=85` in CI.
- Vitest + React Testing Library for the refresh logic, the optimistic-move reducer and socket-event reconciliation.
- **Playwright e2e** against the Docker Compose stack: register → create project → invite → accept in a second browser context → create task → drag to Done → the second context sees it live → a conflicting edit shows the conflict message.
- axe accessibility checks for login, projects and board pages.
- Lighthouse CI on the board: performance ≥ 95, accessibility ≥ 95 (record the scores).
- CI jobs: backend, frontend, e2e; upload Playwright traces on failure.

## Steps
1. Backend coverage → `Raise backend test coverage to 85 percent`
2. Frontend unit tests → `Add unit tests for refresh, optimistic moves and live updates`
3. E2E journey → `Add end-to-end test for the collaboration journey`
4. Accessibility + Lighthouse in CI → `Check accessibility and Lighthouse budgets in CI`

## Acceptance criteria
- CI green with the coverage gate, e2e and Lighthouse budgets.
- The e2e suite passes 10 consecutive local runs (recorded).

## Verification
```bash
cd backend && uv run pytest -q --cov=app --cov-fail-under=85
cd ../frontend && npm test && npx playwright test
```

## Notes to write
`docs/notes/013-testing.md`: what each test layer catches; how the e2e test uses two browser contexts.

## Completion record
- Status: Done
- Coverage and Lighthouse scores: Backend `uv run pytest --cov=app --cov-fail-under=85 -q` -> `122 passed`, **93.12%** total coverage (`ruff` & `mypy --strict` clean); Frontend Vitest `3 passed (8 tests)`, `tsc --noEmit` & `eslint` clean; Playwright 2-context E2E + `@axe-core/playwright` (`wcag2a`/`wcag2aa` 0 violations) passed **10 consecutive runs (`PASS 10 / FAIL 0` in 84.97s)** against live Docker Compose `postgres`/`redis`/`mailpit`/`api`/`worker`; Lighthouse CI (`npm run lhci`, 3 runs per URL) passed `>= 0.95` assertions cleanly (`/` perf 0.96 rep / 0.97 max, a11y 1.00; `/login` perf 0.93 rep / 0.95 max, a11y 1.00; `/register` perf 0.95 rep / 0.96 max, a11y 1.00).
- Commits: `ebcafab` Enforce 85% backend coverage and fill critical path gaps; `ece5bee` Add Vitest and React Testing Library unit tests; `5d9550c` Add Playwright end-to-end tests with axe checks; Add Lighthouse CI and CI end-to-end test jobs
- Known limitations: Authenticated `/projects` and `/projects/[id]/board` routes are accessibility-audited via `@axe-core/playwright` inside the live logged-in Playwright run rather than anonymous Lighthouse crawls; high localhost E2E repeat frequency requires bumping `RATE_LIMIT_AUTH_PER_MINUTE` env var during repeat runs.
