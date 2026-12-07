# Plan 012 — Kanban board: drag-and-drop, optimistic UI, live updates

## Goal
The centrepiece UI: a fast, accessible board where moves feel instant, conflicts are handled gracefully, and teammates' changes appear live. This is the main frontend resume material.

## Concepts you will learn
Optimistic updates with rollback · reconciling server pushes with local state · conflict UX · accessible drag-and-drop (keyboard sensor, live announcements) · URL as state.

## Drift check
```bash
git log --oneline -5; cd frontend && npm run build; cd ../backend && uv run pytest -q
```

## Scope
- `/projects/[id]/board`: four columns; cards show title, assignee avatar, priority, due date.
- **dnd-kit** with pointer and keyboard sensors and screen-reader announcements.
- **Optimistic move:** update the query cache immediately, call `move` with `If-Match`; on 409 roll back and show "Updated by someone else — refreshed"; on network error roll back and allow retry.
- **Live updates:** a WebSocket hook applies incoming events to the cache, ignoring events with an older `version` than cached and echoes of your own change.
- Presence avatars.
- Task drawer (`?task=<id>`): edit fields with conflict handling, live comments, task activity.
- URL-synced, debounced filters and search (`?q=&assignee=&priority=`) using the plan-007 endpoint.
- Shortcuts: `c` create, `/` search, `Esc` close drawer, arrow keys between cards.
- Empty, skeleton-loading and error states.

## Steps
1. Board + data loading → `Add Kanban board with columns and task cards`
2. Drag-and-drop with optimistic moves → `Add drag-and-drop with optimistic moves and rollback`
3. Live updates + presence → `Apply live board updates and show presence`
4. Task drawer → `Add task drawer with comments and conflict handling`
5. Filters, search, shortcuts, states → `Add URL-synced filters, search and keyboard shortcuts`

## Acceptance criteria
- Two windows: a move in one shows in the other in under 1 s.
- Simultaneous edits: the loser sees a clear conflict message and fresh data.
- Fully keyboard-operable; axe reports no serious violations.

## Verification
```bash
cd frontend && npm run lint && npx tsc --noEmit && npm test && npm run build
```
Plus a recorded manual two-window check.

## Notes to write
`docs/notes/012-board.md`: optimistic update lifecycle; how stale socket events are ignored using `version`.

## Completion record
- Status: In progress
- Verification output:
- Commits:
- Known limitations:
