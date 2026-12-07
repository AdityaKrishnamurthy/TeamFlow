# Notes 010 — API Hardening, Rate Limiting, Idempotency & Observability

## Concepts Used

1. **Request IDs & RFC 7807 `application/problem+json` (`RequestIDMiddleware`, `app/core/errors.py`)**
   - Every HTTP/WebSocket request receives a validated client `X-Request-ID` (ASCII `[A-Za-z0-9._-]{1,128}`) or a fresh UUIDv4 stored on `scope["state"]["request_id"]` and bound via `contextvars`.
   - `register_exception_handlers` converts domain errors (`ProblemDetailError`), FastAPI/Starlette HTTP exceptions (`StarletteHTTPException`), validation errors (`RequestValidationError`), and unexpected `Exception`s (500) into RFC 7807 `application/problem+json` containing `type`, `title`, `status`, `detail`, `instance`, and `request_id` — hiding Python stack traces from callers.

2. **Structured JSON Logging (`RequestLoggingMiddleware`, `app/core/logging.py`)**
   - Uses `structlog` via stdlib logging (`teamflow.access`) outputting single-line JSON containing `method`, route template (`resolve_route_template`, defaulting to `"unmatched"`), `status`, `duration_ms`, `user_id`, and `request_id`.
   - `get_current_user` records `request.state.user_id` after JWT validation so logs tie requests to actors without ever logging passwords, tokens, cookies, or request bodies.

3. **Atomic Redis Lua Token-Bucket Rate Limiting (`RateLimitMiddleware`, `app/core/rate_limiter.py`)**
   - Uses an atomic Redis Lua script (`consume_token_bucket`) implementing a lazy-refill token bucket in a single round-trip:
     - Auth (`/auth/*`): 10 req/min keyed by client IP
     - Writes (`POST`/`PUT`/`PATCH`/`DELETE`): 120 req/min keyed by authenticated `user_id` (falling back to IP)
     - Reads (`GET`/`HEAD`, excluding `/health` and `/metrics`): 600 req/min keyed by user/IP
   - Responses include `RateLimit-Limit`, `RateLimit-Remaining`, and `RateLimit-Reset`; throttled requests receive `429` `application/problem+json` with `Retry-After` and `request_id`.

4. **Idempotent Create Retries (`execute_idempotent`, `app/core/idempotency.py`)**
   - `POST /projects`, `/projects/{project_id}/tasks`, `/tasks/{task_id}/comments`, and `/projects/{project_id}/invitations` honor optional `Idempotency-Key` headers using the `idempotency_keys` table (24-hour TTL) and a canonical SHA-256 hash of `(method, path, body)`:
     - Completed + same body -> replays stored HTTP status, JSON body, `Idempotency-Replayed: true`, and `ETag` (on tasks) without duplicate writes.
     - Completed + different body -> `422` `idempotency-key-mismatch`.
     - Concurrent in-flight request (`SET idem:inflight:... NX EX 30` or `IntegrityError` race) -> `409` `idempotency-in-progress`.

5. **Prometheus Metrics & Transport Hardening (`app/core/metrics.py`, `app/core/security.py`, `app/main.py`)**
   - `/metrics` exposes `teamflow_http_requests_total`, `teamflow_http_request_duration_seconds` histograms (bounded by OpenAPI route template cardinality), `teamflow_outbox_backlog` (live `pending` count from Postgres), and `teamflow_websocket_connections_active`.
   - `SecurityHeadersMiddleware`, `BodySizeLimitMiddleware` (1 MiB cap checking both `Content-Length` and chunked stream byte count returning `413` `application/problem+json`), and strict `CORSMiddleware` pinned to `FRONTEND_URL` run cleanly as pure ASGI middlewares.

---

## Interview Q&A

1. **Why use a Redis Lua script for rate limiting instead of `GET` followed by `SET` in Python?**
   A separate `GET` + `SET` has a read-modify-write race condition under concurrency: 50 parallel requests would all read `tokens=1` and all succeed. Redis executes a Lua script atomically as a single command, guaranteeing exact token accounting with one network round-trip.

2. **Why log `route.path` (`/projects/{project_id}/tasks`) instead of `request.url.path` (`/projects/<uuid>/tasks`) in metrics and logs?**
   High-cardinality labels (millions of unique UUIDs or attacker 404 fuzz URLs) explode Prometheus time-series memory and break dashboard aggregation. Using the router template (and `"unmatched"` for unknown routes) keeps cardinality O(number of endpoints).

3. **How do you distinguish an in-flight duplicate request (`409`) from a completed retry (`201`) with `Idempotency-Key`?**
   Acquire a short-TTL Redis `SET NX` in-flight marker `idem:inflight:{user_id}:{key_hash}` while executing the mutation and commit the final `idempotency_keys` record cleanly afterward (falling back to unique constraint inspection on `(user_id, key)`). Concurrent calls hit the active marker and immediately receive `409` instead of piling up DB transactions.

4. **Why wrap pure ASGI middlewares instead of Starlette's `BaseHTTPMiddleware`?**
   `BaseHTTPMiddleware` wraps the response stream with anyio memory object streams, breaking WebSockets/SSE streaming nuances, buffering bodies, and subtle `contextvars` propagation. Pure ASGI middleware (`scope, receive, send`) avoids extra copying, preserves streaming, and enforces chunked body size caps incrementally via `_BodyTooLargeError(BaseException)`.

5. **Why must CORS origins never be `*` when `allow_credentials=True`?**
   Browsers block credentialed cross-origin responses (`cookies` for `/auth/refresh`) when `Access-Control-Allow-Origin: *` is sent, and reflecting arbitrary `Origin` headers lets malicious sites make authenticated CSRF-like cookie calls. Pinning allowed origins to `FRONTEND_URL` prevents untrusted sites from reading responses or refreshing sessions.
