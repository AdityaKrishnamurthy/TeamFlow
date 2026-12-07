# Plan 011 — Frontend foundation: auth, projects, members

## Goal
A clean, accessible Next.js app where users sign up, log in, and manage projects, members and invitations.

## Concepts you will learn
Token handling in a browser app (access token in memory, refresh via httpOnly cookie) · silent refresh with a single in-flight request · TanStack Query caching and invalidation · typed clients from OpenAPI · form validation · protected routes.

## Drift check
```bash
git log --oneline -5; cd frontend && npm run build
```

## Scope
- Typed client generated from the backend OpenAPI schema (`openapi-typescript` + a thin `fetch` wrapper); `npm run gen:api`.
- Auth: register, login, logout; access token in memory; on 401 call `/auth/refresh` **once** (shared promise for concurrent requests), then retry; on failure redirect to login. Send `Idempotency-Key` on creates.
- Pages: `/login`, `/register`, `/projects` (list + create), `/projects/[id]/settings` (rename, delete, members with role selector, pending invites, invite form), `/invite/[token]` (preview + accept).
- Role-aware UI (hide actions the role can't do); the backend still enforces.
- Forms with react-hook-form + zod; problem+json errors shown inline.
- shadcn/ui layout, light/dark theme, responsive to 360 px, visible focus states, labelled inputs.

## Steps
1. API client → `Generate a typed API client from the OpenAPI schema`
2. Auth with silent refresh → `Add login, registration and silent token refresh`
3. Projects → `Add project list and creation`
4. Settings, members, invitations, accept page → `Add project settings, members and invitations`

## Acceptance criteria
- Reloading the page keeps the user logged in.
- Concurrent 401s trigger exactly one refresh call (unit-tested in plan 013).
- No `any`; `tsc --noEmit` clean.

## Verification
```bash
cd frontend && npm run gen:api && npm run lint && npx tsc --noEmit && npm run build
```

## Notes to write
`docs/notes/011-frontend-auth.md`: where tokens live and why; how a shared refresh promise avoids a thundering herd.

## Completion record
- Status: Done
- Verification output: `npm run gen:api` generated `src/lib/api/schema.d.ts` in 74.8ms; `npm run typecheck && npm run lint && npm run build` passed with 0 errors and 0 warnings, compiling `/`, `/_not-found`, `/login`, `/register`, `/projects`, `/projects/[id]/settings`, `/invite/[token]`, `/settings/profile` in 11s.
- Commits: `1af43e3` Generate typed API client from FastAPI OpenAPI schema; `c48bf65` Add auth context with single-flight refresh and login pages; `48c4036` Add projects list and create project modal; Add project settings, member role management and invite flow
- Known limitations: End-to-end browser flows against the live API/Compose stack will be exercised in Plan 013; single-flight refresh unit test with mocked fetch will be added in Plan 013 Vitest suite.
