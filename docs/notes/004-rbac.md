# Plan 004 Notes — Projects, Memberships, and RBAC

## Key Concepts

### 1. Authentication vs Authorization
- **Authentication** (`get_current_user`) answers *"Who are you?"* by verifying the caller's Bearer JWT and loading their `User` row.
- **Authorization** (`require(action)`) answers *"Are you allowed to do this on this project?"* by loading the caller's `ProjectMember` row for `{project_id}` and checking `ROLE_PERMISSIONS`.

### 2. Why one central permission layer (`app/permissions.py`)
Scattering `if member.role in ("owner", "admin"):` inside route handlers causes drift: one endpoint forgets `admin`, another leaks existence to non-members, and changing a rule requires hunting through dozens of files. Putting `Action`, `ROLE_PERMISSIONS`, rank checks (`can_manage_role`, `can_assign_role`, `can_leave_project`), and `require(action)` in a single module lets every route declare its requirement declaratively (`Depends(require(Action.PROJECT_DELETE))`) and enables exhaustive matrix testing of all `4 roles × 14 actions`.

### 3. Why non-members get `404` instead of `403`
Returning `403 Forbidden` to a non-member tells an attacker *"a project with this UUID exists, you just aren't in it"* (existence enumeration). Returning `404 Not Found` whenever `(project_id, current_user.id)` has no membership row hides whether the project exists at all, while actual members who lack privilege for a specific action receive `403 Forbidden`.

### 4. Preserving the single-owner invariant
Every project has exactly one `owner`:
- `POST /projects` inserts the `Project` and the creator's `OWNER` membership in one transaction.
- `PATCH /members/{user_id}` refuses promoting anyone to `owner` or demoting the `owner`.
- `POST /leave` blocks the owner (`409 Conflict`) until ownership is transferred.
- `POST /transfer-ownership` updates `project.owner_id`, promotes the target member to `OWNER`, and demotes the outgoing owner to `ADMIN` atomically in a single transaction.

## Interview Questions & Short Answers

1. **What is the difference between 401, 403, and 404 in a multi-tenant API?**
   `401` means unauthenticated (missing/invalid/expired credentials). `403` means authenticated and recognized as a tenant member, but your role does not permit the action. `404` is returned to non-members on tenant-scoped routes so callers cannot probe which project IDs exist.

2. **Why store memberships in a separate `project_members` table rather than an array on `projects`?**
   A normalized join table with a `(project_id, user_id)` primary key supports fast indexed lookups in both directions ("all projects for user X" and "is user X in project Y?"), enforces one role per user per project, and stores per-membership metadata cleanly.

3. **How do you prevent peer privilege escalation among admins?**
   Role checks compare numeric ranks (`VIEWER=0 < MEMBER=1 < ADMIN=2 < OWNER=3`). `can_manage_role` and `can_assign_role` require strictly lower rank than the caller, so an `admin` cannot demote or remove another `admin` or promote someone to `admin`/`owner`.

4. **Why test the permission matrix with parameterized `(role × action)` tests?**
   Testing every cell of the `PRD.md` matrix against real HTTP requests and `require(action)` dependencies guarantees zero drift between documented rules and implemented endpoints, catching missing permissions or accidental role leaks immediately.

5. **Why keep role checks out of `app/api/` route handlers?**
   Route handlers stay thin and consistent—every route declares its required `Action` in its signature, and security auditors can inspect `app/permissions.py` in one place (`grep -rn "role ==" app/api` returns zero matches).
