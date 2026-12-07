# Plan 006 — Tasks, comments, optimistic locking, activity log

## Goal
Full task and comment management, with lost-update protection (optimistic locking) and an activity log written atomically with each change.

## Concepts you will learn
Optimistic vs pessimistic locking · ETags and `If-Match` · `409 Conflict` · atomic transactions · fractional ordering · audit logs.

## Drift check
```bash
git log --oneline -5; cd backend && uv run pytest -q
```

## Scope
- Tasks: `POST/GET /projects/{id}/tasks`, `GET/PATCH/DELETE /projects/{id}/tasks/{task_id}`, `POST …/{task_id}/move` (status + position).
- The assignee must be a project member (422 otherwise).
- **Optimistic locking:** responses carry `ETag: "<version>"`; `PATCH` and `move` require `If-Match`. Update with `… SET …, version = version + 1 WHERE id = :id AND version = :v`; zero rows → **409** with the current task. Missing `If-Match` → 428.
- Board ordering: numeric `position` between neighbours (fractional indexing); renormalize a column when gaps get too small.
- Comments: `POST/GET /tasks/{task_id}/comments`, `PATCH/DELETE /comments/{id}` (author; admin/owner can delete any).
- Activity row for every create/update/move/delete/comment in the same transaction, with a compact diff in `metadata` (e.g. `{"status": ["todo", "done"]}`).
- `GET /projects/{id}/activity` (newest first).

## Steps
1. Task CRUD + assignee validation → `Add task create, read, update and delete`
2. Optimistic locking → `Add optimistic locking to task updates`
3. Moves with fractional positions → `Add task moves with fractional board positions`
4. Comments → `Add task comments with author permissions`
5. Activity log + feed → `Log task and comment activity in the same transaction`

## Acceptance criteria
- Two clients updating the same version: one succeeds, the other gets 409 (tested).
- If a task update fails, no activity row exists (tested).
- Viewers can't create or move tasks (matrix test extended).
- 1,000 moves into the same gap keep correct order (renormalization tested).

## Verification
```bash
cd backend && uv run pytest -q && uv run mypy app
```

## Notes to write
`docs/notes/006-locking.md`: draw the lost-update problem and how the `version` check prevents it; why audit rows share the transaction.

## Completion record
- Status: In progress
- Verification output:
- Commits:
- Known limitations:
