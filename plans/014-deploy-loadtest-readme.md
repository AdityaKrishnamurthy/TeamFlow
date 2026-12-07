# Plan 014 — Deployment, load testing, README and resume bullets

## Goal
A live, clickable demo and real performance numbers, written up so a recruiter understands it in 60 seconds.

## Concepts you will learn
Deploying a multi-process app (API + worker) · managed Postgres and Redis · migrations on deploy · load-testing methodology (ramp, steady state, percentiles) · finding the bottleneck.

## Drift check
```bash
git log --oneline -5; cd backend && uv run pytest -q; cd ../frontend && npm run build
```

## Scope
1. **Deploy**
   - Neon Postgres, Upstash Redis (TLS), Render web service (API; `alembic upgrade head` in the start command), Render background worker (arq), Vercel (frontend). Document every env var in `docs/deploy.md`.
   - Put frontend and API on one parent domain (e.g. `teamflow.adityak.tech` and `api.teamflow.adityak.tech`) so the refresh cookie is first-party.
   - A **demo account** with sample data, reset nightly by a scheduled job; credentials shown on the login page.
   - Production email: shown in the admin outbox view unless the owner adds a free SMTP provider key.
2. **Load test (k6)** in `loadtest/`
   - Scenarios: browse board (list/search), move tasks (PATCH with If-Match), mixed 80/20 read/write.
   - Run **locally against Docker Compose** with the plan-007 seed: ramp to N virtual users, 5-minute steady state.
   - Record requests/second, p50/p95/p99, error rate and the bottleneck observed. Tune one thing (pool size, an index, a query) and re-run; record the difference.
   - Append results to `docs/perf.md` with hardware and settings.
3. **README:** pitch paragraph, live link + demo login, GIF of two windows syncing, Mermaid architecture diagram (Next.js → FastAPI ×N → Postgres / Redis pub-sub / arq worker → SMTP), features, design decisions (link `docs/DECISIONS.md`), performance table, run and test instructions.
4. **Resume bullets:** 3 backend and 2 frontend bullets in `docs/resume-bullets.md`, using only measured numbers.

## Steps
1. Deploy → `Deploy API, worker and frontend with managed Postgres and Redis`
2. Demo account → `Add demo account with nightly reset`
3. Load tests → `Load test the API and document results`
4. README → `Write README with architecture, decisions and performance`
5. Bullets → `Draft resume bullets from measured results`

## Acceptance criteria
- The live URL works end to end, including live updates between two browsers and the invitation flow.
- `docs/perf.md` has k6 summary tables with stated hardware and settings.
- A stranger can run the project locally from the README.

## Verification
```bash
k6 run loadtest/mixed.js
curl -s https://<api-domain>/health
```

## Notes to write
`docs/notes/014-deploy-and-load.md`: what p95 means, why local runs give stable numbers, what limited throughput.

## Completion record
- Status: In progress
- Live URL:
- k6 results:
- Commits:
