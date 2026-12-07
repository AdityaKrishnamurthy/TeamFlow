# Plan 002 Notes — Database Schema and Migrations

## Key Concepts

### 1. Why UUIDs instead of auto-incrementing integers
UUID primary keys prevent sequential ID enumeration (`/projects/1`, `/projects/2` exposing tenant count or allowing guessing), can be generated safely before hitting the database (or across distributed workers), and avoid single-sequence contention at scale.

### 2. Why a join table (`project_members`) for memberships
Users and projects have a many-to-many relationship where each link carries an attribute (`role`). Modeling it as `project_members(project_id, user_id, role)` with a composite primary key guarantees at the database level that a user cannot hold two conflicting roles in the same project.

### 3. What each `ON DELETE` choice means
- **`CASCADE`** (`projects -> tasks`, `tasks -> comments`, `projects -> project_members`, `users -> refresh_tokens`): deleting a parent removes dependent child rows automatically because tasks/comments/memberships have no meaning without their project.
- **`SET NULL`** (`tasks.assignee_id -> users.id`, `comments.author_id -> users.id`, `activity_logs.actor_id -> users.id`): deleting a user preserves the project's tasks, comments, and audit history instead of destroying shared project work.
- **`RESTRICT`** (`projects.owner_id -> users.id`): blocks deleting a user who still owns a project, preserving the single-owner invariant until ownership is transferred or the project is deleted.

### 4. Why `version` exists on `tasks`
`version` (default `1`) enables optimistic concurrency control. When two people open the same task simultaneously and both edit it, the update checks `WHERE id = :id AND version = :expected_version`. The second save affects zero rows and returns `409 Conflict` instead of silently overwriting the first person's changes.

### 5. Why tests run against real PostgreSQL (via Testcontainers)
SQLite lacks PostgreSQL-specific features TeamFlow relies on: functional indexes (`lower(email)`), partial unique indexes (`WHERE accepted_at IS NULL`), `JSONB`, native `ENUM`s, `NUMERIC` precision, and later `tsvector` + GIN indexes and `SELECT ... FOR UPDATE SKIP LOCKED`. Running tests inside a real Postgres 16 container wrapped in rolled-back per-test savepoints gives production parity with fast isolation.

## Interview Questions & Short Answers

1. **Why use a partial unique index on `invitations` instead of a plain `UNIQUE (project_id, email)`?**
   A plain unique constraint would block re-inviting someone who previously accepted an invite, left the project, and needs to be invited again. Indexing `(project_id, lower(email)) WHERE accepted_at IS NULL` enforces at most one *pending* invite while allowing historical accepted invites.

2. **How does `join_transaction_mode="create_savepoint"` keep Testcontainers tests fast?**
   Migrations run once per pytest session. Each test opens a database transaction and runs inside a `SAVEPOINT`; even if application code calls `session.commit()`, only the savepoint releases, and the outer transaction rolls back cleanly in teardown.

3. **Why use `lower(email)` in a functional unique index instead of relying solely on application lowercasing?**
   Application code can have bugs or bypasses (scripts, admin queries). A unique index on `lower(email)` makes case-insensitive uniqueness an unbreakable database invariant.

4. **Why store `Numeric` instead of `Float` for Kanban `position`?**
   Binary floating-point numbers accumulate rounding errors after repeated midpoint splits (e.g., `0.1 + 0.2`), causing two cards to collapse to the same value earlier. Arbitrary-precision `Numeric` (`Decimal` in Python) preserves exact decimal midpoints until renormalization is needed.

5. **Why defer adding the full-text `search_vector` GIN index until Plan 007?**
   To measure the before/after query execution plan (`EXPLAIN ANALYZE` Seq Scan vs Bitmap/GIN Index Scan) against 200,000 seeded rows rather than assuming an index helped.
