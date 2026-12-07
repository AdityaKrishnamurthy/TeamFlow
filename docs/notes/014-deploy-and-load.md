# Notes 014 — Cloud Deployment, `k6` Load Testing & Bottleneck Analysis

## Concepts Used

1. **What `p95` and `p99` Actually Measure**
   - Averages hide tail pain: if 90% of requests finish in `25 ms` and 10% wait behind lock contention or GC for `400 ms`, the average looks fine (`62 ms`) while 1 in 20 user interactions feels sluggish.
   - `p95 = 89.47 ms` means **95% of all 9,882 requests finished in <= 89.47 ms**; `p99 = 138.51 ms` tracks the slowest 1% tail excluding rare outliers.

2. **Why Local Compose `k6` Gives Repeatable Before/After Signals**
   - Running `grafana/k6` on the Docker Compose network against local Postgres 16 + Redis 7 eliminates shared internet jitter and multi-tenant noisy neighbors on free cloud tiers.
   - Holding hardware, DB size (`200,000` seeded tasks), and `50 VU` think time constant lets before-vs-after comparisons isolate exact code/configuration bottlenecks cleanly.

3. **Diagnosing What Limited Throughput (`123 req/s` -> `326 req/s`)**
   - Because Plan 007's indexes had already brought Postgres queries down below `5 ms`, the first `k6` run exposed **Python single-worker event-loop CPU saturation** under 50 concurrent VUs (`p95 = 370.60 ms`, `p50 = 177.29 ms`).
   - Three small, clean changes fixed the bottleneck:
     1. Caching the registered Redis Lua `AsyncScript` in `WeakKeyDictionary` (`backend/app/core/rate_limiter.py`) instead of calling `redis.register_script(...)` on every HTTP call.
     2. Running Uvicorn with `--workers 4` across multiple OS processes so Pydantic serialization of `50`-card payloads (~23 KB/response) and asyncpg I/O scale across cores cleanly.
     3. Passing `--no-access-log` to Uvicorn because `RequestLoggingMiddleware` already emits structured `structlog` JSON access logs.

4. **Email Validation Gotcha Found During Load Testing (`.local` vs `.app`)**
   - Pydantic's `EmailStr` (`email-validator`) rejects RFC-reserved `.local` domains (`demo@teamflow.local`), which surfaced immediately when `k6` hit `/auth/login` against the live API. Updating `reset_demo.py`, `seed_large.py`, and `render.yaml` to `@teamflow.app` fixed demo sign-in cleanly.

5. **Managed Cloud Architecture (`docs/deploy.md` & `render.yaml`)**
   - Stateless web (`teamflow-api`), worker (`teamflow-worker`), and daily demo reset cron (`teamflow-demo-reset`) containers deploy declaratively via `render.yaml` backed by Neon Postgres 16 (`?ssl=require`), Upstash Redis 7 (`rediss://`), and Vercel Next.js App Router (`frontend/vercel.json`).

---

## Interview Q&A

1. **Why run `k6` locally against Docker Compose instead of stress-testing free-tier Neon/Render directly?**
   Free cloud instances throttle CPU, limit DB connections, and add cross-region WAN jitter that obscures application regressions. Benchmarking against local Docker Compose with 200k seeded rows produces deterministic, comparable before/after latency percentiles without getting IP-banned by cloud providers.

2. **When database queries already run in under 5 ms, why can HTTP `p95` still exceed 350 ms?**
   A single Python process is still subject to the GIL and single event-loop scheduling: serializing 50 Pydantic models per request (~23 KB JSON), verifying JWT signatures, and formatting logs queue behind one CPU core at 50 concurrent VUs. Multi-worker Uvicorn (`--workers 4`) eliminates single-core queueing immediately because all state lives in Postgres and Redis.

3. **Why use `WeakKeyDictionary` to cache `redis.register_script(...)` instead of a plain global variable?**
   In integration tests, each test fixture constructs a fresh async `Redis` client on the Testcontainers URL and closes it afterward. A plain global variable holding one `AsyncScript` bound to an old client breaks across fixtures or leaks closed connections; `WeakKeyDictionary[Redis, AsyncScript]` caches per active client instance and garbage-collects automatically when closed.

4. **How do you make nightly demo workspace resets safe in production?**
   `scripts/reset_demo.py` scopes cleanup strictly to the fixed `DEMO_EMAIL` user and `DEMO_PROJECT_NAME`, deleting only demo rows before re-inserting deterministic sample tasks, avoiding `TRUNCATE` so real signed-up users' projects stay untouched.

5. **What cross-domain cookie issue must be considered when Vercel (`vercel.app`) talks to Render (`onrender.com`)?**
   Modern browsers block `SameSite=Lax` cookies from XHR/fetch requests across different top-level domains (`vercel.app` vs `onrender.com`). Either front both under subdomains of one apex domain (`app.domain` + `api.domain`) or proxy `/api/*` through Next.js rewrites so the browser treats `/auth/refresh` cookies as first-party.
