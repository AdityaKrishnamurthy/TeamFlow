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
- Hosted deployment (December 22): frontend `https://teamflow-ecru-phi.vercel.app`,
  API `https://teamflow-api-6mwl.onrender.com`; Render Free in Singapore with
  Neon and Upstash Free (TLS, Singapore). Render deploy reached `live` and
  `/health` returned 200. Hosted API smoke checks passed register/login,
  project/task writes, task reads, and deletion. Public browser registration
  created an account, then project/task creation and WebSocket Live state worked.
  MIT license, GitHub About, website, topics, and README live link updated.
  Email delivery, demo seed/nightly reset, and cross-browser cookie behavior
  remain outstanding; this plan stays Blocked until its remaining criteria pass.
- Browser verification: registration created a real account and navigated to
  Projects; sign-out returned to login; signing in with the same credentials
  succeeded; a reload restored the session. Replaced the personal-name
  placeholder and aligned frontend password validation with the backend's
  10–128 character requirement. Frontend production build passed.
- December 22 Neon setup: CLI linked project `orange-firefly-59009398` / `production`;
  `neon deploy` succeeded and refreshed ignored credentials. All four Alembic
  migrations applied through `292e0b83649d`. The running API passed register,
  login, create project, create task, read task, and delete project checks against
  Neon; temporary test data was removed. Production frontend build passed and
  `/` returned 200. Baseline: 125 backend tests passed after starting Docker.
  Final suite: 128 tests passed in 37.87s, including three URL/TLS regression tests.
  Ruff and strict mypy passed. Vercel MCP was registered globally and OAuth login
  succeeded; hosted frontend/API and Upstash provisioning remain outstanding.
- Status: Blocked (all local engineering deliverables, load testing, tuning, README, and resume bullets complete; live cloud URLs await user Neon/Upstash/Render/Vercel credentials)
- Live URL: Pending user cloud credentials (declarative configs ready in `render.yaml`, `frontend/vercel.json`, and `docs/deploy.md`)
- k6 results: Baseline (`1` worker, 50 VUs, 30s against 200k-task Compose API): `123.11 req/s`, `3,718` reqs, `0.00%` failed, `p50=177.29ms`, `p95=370.60ms`. Tuned (`4` workers, `--no-access-log`, `WeakKeyDictionary` Lua cache): `326.20 req/s` (**2.65x**), `9,882` reqs, `0.00%` failed, `p50=28.80ms`, `p95=89.47ms` (**4.14x faster**), `p99=138.51ms`.
- Commits: `3ce4f45` Add deployment configs, guide and demo workspace reset; `903e1f9` Add k6 load test and tune multi-worker throughput; Document architecture, benchmarks and resume bullets
- Known limitations: Public cloud deployment to Neon, Upstash, Render, and Vercel is prepared via `render.yaml`, `frontend/vercel.json`, `scripts/reset_demo.py`, and `docs/deploy.md`, and awaits external provider credentials/API keys to provision live URLs.
