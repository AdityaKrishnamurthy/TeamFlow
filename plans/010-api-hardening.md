# Plan 010 — API hardening: rate limits, idempotency, errors, logs, metrics

## Goal
Make the API behave like a production service: resistant to abuse, safe to retry, consistent errors, and observable.

## Concepts you will learn
Token-bucket rate limiting in Redis (atomic Lua) · idempotency keys · RFC 7807 problem details · request IDs · structured logging · RED metrics (rate, errors, duration) · security headers and CORS.

## Drift check
```bash
git log --oneline -5; cd backend && uv run pytest -q
```

## Scope
- **Rate limiting:** a Redis token bucket in one Lua script. Auth endpoints 10/min per IP; writes 120/min per user; reads 600/min per user. 429 with `Retry-After` and `RateLimit-*` headers.
- **Idempotency keys:** `Idempotency-Key` on create endpoints (projects, tasks, comments, invitations). Store status + body for 24 h; same key + same body hash → stored response; same key + different body → 422; concurrent duplicate → 409 "in progress".
- **Errors:** one handler producing `application/problem+json` (`type`, `title`, `status`, `detail`, `instance`, `request_id`) for validation, auth, permission, conflict, rate-limit and unexpected errors. No stack traces to clients.
- **Request IDs:** middleware reads or creates `X-Request-ID`; included in logs and responses.
- **Logs:** structlog JSON: method, route template, status, duration_ms, user_id, request_id. Never tokens or bodies.
- **Metrics:** `/metrics` (prometheus-client): request count and latency histograms by route and status, outbox backlog gauge, active WebSocket gauge.
- Security headers, strict CORS from `FRONTEND_URL`, request body size limit.

## Steps
1. Problem+json + request IDs → `Return RFC 7807 errors with request IDs`
2. Structured logs → `Add structured JSON request logging`
3. Rate limiter → `Rate limit requests with a Redis token bucket`
4. Idempotency keys → `Support idempotency keys on create endpoints`
5. Metrics, headers, CORS → `Expose Prometheus metrics and tighten security headers`

## Acceptance criteria
- The 11th login attempt in a minute → 429 with `Retry-After` (tested).
- Two identical `POST /tasks` with one key (including concurrent) create one task (tested).
- Every error type matches the problem+json schema (tested).
- `/metrics` exposes the listed series.

## Verification
```bash
cd backend && uv run pytest -q && curl -s localhost:8000/metrics | head
```

## Notes to write
`docs/notes/010-hardening.md`: the token bucket; why idempotency matters on flaky networks; RED metrics.

## Completion record
- Status: Done
- Verification output: `uv run ruff format --check . && uv run ruff check . && uv run mypy app && uv run pytest -q` -> `119 passed, 3 warnings in 39.48s` (8 hardening tests covering X-Request-ID, RFC 7807 + 500 hiding, structlog JSON logs omitting secrets, Lua 10/min auth / 120/min write / 600/min read token buckets + 429 `Retry-After`, Idempotency-Key 201 replay / 422 mismatch / 409 concurrent inflight / expiry, `/metrics` Prometheus output, security headers, strict CORS from `FRONTEND_URL`, and 1 MiB body cap for both Content-Length and streamed requests).
- Commits: `30a63e3` Return RFC 7807 errors with request IDs; `fa4ceb7` Add structured JSON request logging; `0ba6079` Rate limit requests with a Redis token bucket; `407af8b` Support idempotency keys on create endpoints; Expose Prometheus metrics and tighten security headers
- Known limitations: `RateLimitMiddleware` fails open (with warning log) if Redis is unreachable so temporary cache outages do not break reads; `teamflow_outbox_backlog` is polled on `/metrics` scrape rather than pushed across worker processes.
