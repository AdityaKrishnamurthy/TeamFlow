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
- Status: In progress
- Coverage and Lighthouse scores:
- Commits:
- Known limitations:
