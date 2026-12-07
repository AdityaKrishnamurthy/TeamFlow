# Plan 004 — Projects, memberships and the permission layer (RBAC)

## Goal
Project CRUD and membership management, with every authorization decision made by one permission module that implements the role matrix in `PRD.md`.

## Concepts you will learn
Authentication vs authorization · role-based access control · least privilege · 404 vs 403 (not leaking existence) · parameterized tests.

## Drift check
```bash
git log --oneline -5; cd backend && uv run pytest -q
```

## Scope
- `app/permissions.py`: an `Action` enum (`PROJECT_VIEW`, `TASK_EDIT`, `MEMBER_INVITE`, `PROJECT_DELETE`, …), one `ROLE_PERMISSIONS` mapping, and a `require(action)` FastAPI dependency that loads the caller's membership for the path's `project_id`.
- Non-members get **404** on every project route; members without permission get **403**.
- Endpoints: `POST/GET /projects`, `GET/PATCH/DELETE /projects/{id}`, `GET /projects/{id}/members`, `PATCH /projects/{id}/members/{user_id}`, `DELETE /projects/{id}/members/{user_id}`, `POST /projects/{id}/leave`, `POST /projects/{id}/transfer-ownership`.
- Rules: the creator becomes `owner`; admins can't change or promote to owner; exactly one owner always; the owner can't leave without transferring.
- Activity log rows for membership changes, in the same transaction.
- **Permission matrix test:** one parameterized test per (role × action), generated from the PRD table.

## Steps
1. Permission module + dependency → `Add central permission layer for project roles`
2. Project CRUD → `Add project create, read, update and delete`
3. Membership management + ownership rules → `Add member role changes, removal and ownership transfer`
4. Matrix tests → `Test every role and action combination`

## Acceptance criteria
- No route checks roles inline; all use `require(...)`.
- The matrix test covers 4 roles × every action and passes.
- Non-member access returns 404 (tested).
- The single-owner invariant holds across all endpoints (tested).

## Verification
```bash
cd backend && uv run pytest -q
grep -rn "role ==" app/api || echo "no inline role checks"
```

## Notes to write
`docs/notes/004-rbac.md`: authn vs authz, why one permission layer, why 404 for non-members.

## Completion record
- Status: Done
- Verification output:
  - `uv run pytest -q`: `82 passed in 9.28s` (including all 56 parameterized `(4 roles × 14 actions)` PRD matrix tests via `require()`, non-member 404 tests, and single-owner invariant tests).
  - `uv run ruff check .`: `No issues found`; `uv run mypy app`: `No issues found`.
  - `Select-String -Path app\api\*.py -Pattern "role =="`: `no inline role checks`.
- Commits:
  - `86597c5` Add central permission layer for project roles
  - `7003d52` Add project create, read, update and delete
  - `ca7db9c` Add member role changes, removal and ownership transfer
  - `Test every role and action combination` (final step)
- Known limitations: None.
