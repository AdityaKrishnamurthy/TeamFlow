# Plans Index — TeamFlow

Run plans in order. One plan at a time. Update status and the plan's completion record as you go.

| Plan | Milestone | Status | Depends on | Est. |
|---|---|---|---|---|
| 001 | Repository setup, tooling, CI skeleton | In progress | — | 1 day |
| 002 | Database schema and migrations | Ready | 001 | 1 day |
| 003 | Authentication: Argon2, JWT, rotating refresh tokens | Ready | 002 | 2 days |
| 004 | Projects, memberships and the permission layer (RBAC) | Ready | 003 | 1–2 days |
| 005 | Invitations | Ready | 004 | 1 day |
| 006 | Tasks, comments, optimistic locking, activity log | Ready | 004 | 2 days |
| 007 | Search, filtering, cursor pagination, query performance | Ready | 006 | 1–2 days |
| 008 | Transactional outbox and background worker | Ready | 005, 006 | 2 days |
| 009 | Real-time board updates (WebSockets + Redis pub/sub) | Ready | 008 | 1–2 days |
| 010 | API hardening: rate limits, idempotency, errors, logs, metrics | Ready | 006 | 1–2 days |
| 011 | Frontend foundation: auth, projects, members | Ready | 005, 010 | 2 days |
| 012 | Kanban board: drag-and-drop, optimistic UI, live updates | Ready | 009, 011 | 3 days |
| 013 | Test hardening: coverage, Playwright, Lighthouse | Ready | 012 | 1–2 days |
| 014 | Deployment, load testing, README and resume bullets | Ready | 013 | 2 days |

Total: about 4 weeks at a learn-while-building pace.

## Status rules
- `Ready`: can start once dependencies are `Done`.
- `In progress`: drift check passed, work started.
- `Blocked`: a dependency or owner decision is missing; write why.
- `Done`: all acceptance criteria met and verification output recorded. Never mark done because files exist.

## Every plan contains
Goal · Concepts you will learn · Drift check · Scope / Out of scope · Steps (each with a suggested commit title, following the commit rules in `AGENTS.md`) · Acceptance criteria · Verification · Notes to write · Completion record.
