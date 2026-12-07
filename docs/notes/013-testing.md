# Notes 013 — Testing Pyramid, Two-Context E2E, Accessibility & Lighthouse CI

## What Each Test Layer Catches

1. **Backend Integration Tests against Real Postgres + Redis (Testcontainers, 93.12% coverage)**
   - Catches SQL syntax, PostgreSQL-specific behavior (partial unique indexes, `tsvector` GIN ranking, `FOR UPDATE SKIP LOCKED`, `NUMERIC(20,10)` midpoint renormalization), Redis Lua rate-limiting atomicity, and real two-process WebSocket Pub/Sub fan-out.
   - CI enforces `--cov-fail-under=85` (`122 passed`, `93.12%` achieved across `app/`).

2. **Frontend Unit Tests (`Vitest` + `React Testing Library`, 8 tests across 3 files)**
   - Catches pure client-logic bugs quickly in sub-second jsdom runs without launching browsers:
     - `createApiClient` single-flight `/auth/refresh` deduplication under 5 parallel `401` responses and `Idempotency-Key` stability across refresh retries.
     - `board-state.ts` deep decimal sorting, optimistic neighbor computation + snapshot preservation, and monotonic WebSocket `version` gating.
     - `KanbanColumn` + `KanbanCardView` rendering, click callbacks, and viewer read-only UI state.

3. **Two-Context Browser End-to-End Tests (`Playwright` + `@axe-core/playwright`, 10/10 runs passed)**
   - Runs Chromium against the live Docker Compose backend (`postgres`, `redis`, `mailpit`, `api`, `worker`) and production-built Next.js frontend (`next build && next start`):
     - Opens **two isolated `browser.newContext()` instances** (`ownerCtx`, `memberCtx`) with separate cookies and memory.
     - Proves async invitation delivery via Postgres outbox -> `arq` worker -> Mailpit -> `/invite/[token]` acceptance -> live WebSocket task creation -> `dnd-kit` drag-and-drop move synchronization -> drawer comments.
     - `@axe-core/playwright` (`wcag2a`, `wcag2aa`) verifies zero serious/critical accessibility violations on `/`, `/login`, `/projects`, and `/projects/[id]/board` — during testing, Axe caught an initial `4.34:1` contrast violation on muted avatar/badge surfaces (`#737373` on `#f5f5f5`), which was fixed cleanly across avatars, role badges, and priority pills.

4. **Lighthouse CI (`@lhci/cli`)**
   - Audits production builds across `/`, `/login`, and `/register` against `>= 0.95` performance and accessibility thresholds.
   - Initial runs showed `/login` and `/register` blocked LCP at ~3.7 s because wrapping the entire form card inside `<Suspense fallback={<Skeleton />}>` delayed painting until client hydration. Isolating URL query reading (`new URLSearchParams(window.location.search)`) so SSR renders the form card directly dropped LCP to ~760 ms and brought all Lighthouse CI assertions cleanly over 0.95 (1.00 accessibility across all three routes).

---

## Interview Q&A

1. **Why test with two separate `browser.newContext()` instances in Playwright instead of two tabs in one context?**
   Two tabs in one `BrowserContext` share the same cookie jar (`refresh_token` `HttpOnly` cookie) and `localStorage`, so logging in as the invited teammate would overwrite the owner's session. Two separate `BrowserContext`s model two real distinct users on different machines with independent JWTs, cookies, and WebSockets.

2. **Why not mock PostgreSQL or Redis in backend tests?**
   Mocks do not implement Postgres transactional visibility, `SELECT ... FOR UPDATE SKIP LOCKED`, GIN `websearch_to_tsquery` ranking, conditional `UPDATE ... WHERE version = :v`, or Redis Lua scripts. Using Testcontainers tests the real engine SQL paths with per-test rolled-back transactions keeping total runtime under a minute.

3. **How do you make WebSocket + drag-and-drop E2E tests non-flaky across 10 consecutive runs?**
   Wait explicitly for state-based readiness (`Live` WS status badge, unique per-run user emails, polling Mailpit until email arrives rather than fixed `sleep()`), cross the `@dnd-kit/core` `6 px` pointer activation threshold explicitly in `mouse.move` steps, and adjust `RATE_LIMIT_AUTH_PER_MINUTE` for repeated localhost bursts.

4. **What did Lighthouse CI reveal about Next.js App Router + `<Suspense>` on auth pages?**
   Wrapping an entire login/register card in `<Suspense fallback={<Skeleton />}>` just to call `useSearchParams()` forces the browser's Largest Contentful Paint to wait for client JS download and hydration (~3.7 s on throttled mobile). Rendering the form directly in SSR HTML cut LCP from ~3.7 s to ~760 ms.

5. **What bug did `axe-core` catch that manual visual inspection missed?**
   Shadcn's default `text-muted-foreground` (`#737373`) over `bg-muted` (`#f5f5f5`) yielded `4.34:1` contrast — just shy of WCAG 2.1 AA's `4.5:1` requirement for normal-sized text on avatar initials and muted badges. Switching those pills/avatars to `text-foreground` brought WCAG 2 AA violations to zero and Accessibility score to 100.
