# Notes 011 — Frontend Foundation, Typed API Client & Auth Session Handling

## Concepts Used

1. **OpenAPI TypeScript Codegen (`npm run gen:api`, `frontend/scripts/gen-api.mjs`)**
   - `backend/scripts/export_openapi.py` exports FastAPI's live OpenAPI schema directly from `create_app()` without requiring a running server, and `openapi-typescript` generates `frontend/src/lib/api/schema.d.ts` and strongly-typed aliases in `src/lib/api/types.ts`.
   - Zero `any` types appear anywhere in `src/lib/api/client.ts` or page forms; backend schema edits immediately surface as TypeScript compile errors across the frontend.

2. **In-Memory Access Tokens + Single-Flight Refresh Deduplication (`createApiClient`)**
   - The short-lived JWT access token is stored strictly in a JavaScript module closure inside `createApiClient`, never in `localStorage` or `sessionStorage`, minimizing XSS exposure.
   - The refresh token lives only in an `HttpOnly`, `SameSite=Lax` cookie scoped to `/auth`.
   - If 5 dashboard/board API queries return `401 Unauthorized` simultaneously when the access token expires, `refreshAccessToken()` stores the active Promise in `refreshPromise` so only **one** `POST /auth/refresh` request hits the server (preventing refresh token rotation reuse-detection false positives!) and replays every queued request once with the renewed token.

3. **Client-Generated `Idempotency-Key` Headers**
   - Create actions (`api.projects.create`, `api.invitations.create`, `api.tasks.create`, `api.comments.create`) generate a `crypto.randomUUID()` `Idempotency-Key` once per request attempt, reusing that exact key if a token refresh triggers an automatic retry so network hiccups never create duplicate projects or tasks.

4. **Form Validation, Accessible Base UI Controls & Theme Persistence**
   - `react-hook-form` paired with `zod` (`@hookform/resolvers/zod`) validates login, registration, profile, project creation, project details, and invitation forms before hitting the API and surfaces RFC 7807 `ProblemDetail.detail` (including `429 Retry-After` guidance) cleanly in accessible `<Alert>` banners.
   - `ThemeProvider` uses React 19's `useSyncExternalStore` over `localStorage` + `prefers-color-scheme` to toggle `.dark` without cascading effect re-renders.

5. **Safe Redirects & Partial Prerendering (`Cache Components`)**
   - Login/register redirects pass `?next=...` through `sanitizeNextPath()` (requiring single leading `/` and rejecting `//...` protocol-relative URLs) to prevent open-redirect vulnerabilities, and `useSearchParams()` / dynamic `useParams()` routes sit cleanly inside `<Suspense>` boundaries for Next 16 Cache Components.

---

## Interview Q&A

1. **Why store the JWT access token in JS memory rather than `localStorage`, and how do you handle page refreshes?**
   Any XSS script can read `localStorage` across the origin, whereas a closure variable is unreachable outside module scope and disappears on tab close. On full page reload, `AuthProvider` calls `POST /auth/refresh` with `credentials: "include"` so the browser sends the `HttpOnly` cookie and restores a fresh in-memory JWT automatically.

2. **Why is single-flight `/auth/refresh` deduplication critical when using refresh token rotation?**
   With rotating refresh tokens and reuse detection (`Plan 003`), two concurrent `POST /auth/refresh` calls using the same cookie look like replay theft: the second request hits a revoked token and revokes the whole family! Sharing one in-flight `refreshPromise` guarantees only one rotation occurs per expiration.

3. **Where should the `Idempotency-Key` be generated — inside `executeFetch` retries or once before retries?**
   Once per logical user mutation before auth-refresh retries. If an initial `POST /projects` fails with 401 before executing or during a transient gateway timeout and retries, reusing the same key guarantees at-most-once creation.

4. **How do you prevent open redirects on `?next=` login redirects?**
   Check that `next` begins with `/` and NOT `//` (which browsers treat as protocol-relative external hosts like `//evil.com`), falling back to `/projects` otherwise.

5. **Why derive frontend types from FastAPI's OpenAPI schema instead of maintaining parallel TypeScript interfaces?**
   Hand-written interfaces silently drift from Pydantic schemas (e.g., optional vs nullable fields or renamed move fields like `prev_task_id` vs `before_id`). Automated OpenAPI TypeScript codegen catches contract mismatches at `tsc --noEmit` compile time.
