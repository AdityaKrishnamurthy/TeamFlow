# Plan 006 Notes — Tasks, Comments, Optimistic Locking, and Activity Log

## The Lost-Update Problem and Optimistic Concurrency

```mermaid
sequenceDiagram
    actor A as Client A
    actor B as Client B
    participant API as FastAPI + Postgres

    A->>API: GET /tasks/1 (version=1, ETag: "1")
    B->>API: GET /tasks/1 (version=1, ETag: "1")

    A->>API: PATCH /tasks/1 (If-Match: "1", title="Fix auth")
    API->>API: UPDATE tasks SET title='Fix auth', version=2 WHERE id=1 AND version=1 (1 row)
    API-->>A: 200 OK (ETag: "2", version=2)

    B->>API: PATCH /tasks/1 (If-Match: "1", priority="urgent")
    API->>API: UPDATE tasks SET priority='urgent', version=2 WHERE id=1 AND version=1 (0 rows!)
    API-->>B: 409 Conflict (ETag: "2", current={version: 2, title: "Fix auth"})
```

## Key Concepts

### 1. Optimistic vs Pessimistic Locking
- **Pessimistic locking** (`SELECT ... FOR UPDATE`) holds a database lock while a user thinks/edits, which doesn't work across stateless HTTP requests.
- **Optimistic locking** lets anyone read a task with its `ETag: "<version>"` and validates `WHERE id = :id AND version = :expected_version` atomically inside the `UPDATE` statement. If someone else modified the task first, `0` rows match and the second caller gets `409 Conflict` with the latest state instead of silently overwriting the first user's work.

### 2. Why `If-Match` is required (`428 Precondition Required`)
If `PATCH` or `move` treated `If-Match` as optional, a forgetful client could bypass version checks and cause lost updates. Returning `428` when `If-Match` is omitted guarantees every mutation specifies the version it read.

### 3. Fractional Indexing + Column Renormalization
Moving a card between neighbor positions `A` and `B` takes `(A + B) / 2` in arbitrary-precision `Numeric` (`Decimal`), so reordering updates **one row** instead of shifting every task in the column. When repeated splits shrink a gap below `1e-6`, the server locks that column (`FOR UPDATE`) and resets all positions cleanly to `1000, 2000, 3000, ...`, allowing thousands of consecutive moves into the same slot without precision exhaustion.

### 4. Why `activity_logs` are written in the same transaction
Writing the `ActivityLog` row in the same SQLAlchemy session commit as the task or comment mutation guarantees **atomicity**: if a `PATCH` fails validation (`422`) or optimistic locking (`409`), the transaction rolls back or never inserts the audit row—so the activity feed never records phantom changes that didn't happen.

## Interview Questions & Short Answers

1. **Why use `UPDATE ... SET version = version + 1 WHERE id = :id AND version = :v` instead of reading `task.version` in Python and checking `if task.version != expected:`?**
   Checking in Python alone has a TOCTOU (time-of-check to time-of-use) race condition between two concurrent requests. Putting `AND version = :v` in the SQL `WHERE` clause makes the check-and-increment atomic in PostgreSQL.

2. **What HTTP status codes do you use for missing `If-Match` vs stale `If-Match`?**
   `428 Precondition Required` when `If-Match` is missing, `400 Bad Request` when malformed, and `409 Conflict` (including the current task representation and fresh `ETag` header) when the version no longer matches.

3. **Why did you capture `old_snapshot` before `UPDATE ... RETURNING(Task)`?**
   SQLAlchemy's identity map updates the tracked `Task` object in-place when `RETURNING(Task)` yields the new row. Capturing old values beforehand ensures the activity diff `[old, new]` reflects the real before-and-after state.

4. **Why renormalize only when gaps drop below `1e-6` instead of using integer array indexes?**
   Integer indexes (`1, 2, 3`) require updating every row below the moved card on every drag. Fractional indexing updates a single row 97%+ of the time and only touches sibling rows once every ~30 splits into the exact same slot.

5. **How do comment routes without `project_id` in the URL enforce project roles cleanly?**
   Dedicated dependencies (`require_task`, `require_comment_edit`, `require_comment_delete`) in `app/permissions.py` join `Comment -> Task -> Project -> ProjectMember` in one query so route handlers still contain zero inline role checks.
