# Plan 007 Notes — Full-Text Search, Keyset Pagination, and Query Performance

## Key Concepts

### 1. Why `OFFSET` pagination degrades linearly with depth
`OFFSET 10000 LIMIT 20` forces PostgreSQL to scan, sort, and discard the first 10,000 matching rows before emitting rows 10,001–10,020 (`O(offset + limit)` work, 5,928 buffer hits and 17.65 ms on our 200k-task table). **Keyset (cursor) pagination** encodes the last seen `(sort_value, id)` pair and queries `WHERE (created_at, id) < (:v, :id) LIMIT 20`, letting a B-tree index seek directly to the exact boundary in `O(log N)` regardless of page depth—so Page 500 runs in **0.63 ms** with **5 buffer hits**, matching Page 1 (`0.63 ms`).

### 2. How PostgreSQL GIN indexes accelerate full-text search
- `to_tsvector('english', text)` tokenizes words, removes stop words ("the", "is"), and stems lexemes (`"running"` → `'run'`).
- A **GIN (Generalized Inverted Index)** maps each stemmed lexeme to a sorted list of matching heap tuple IDs (like the index at the back of a book).
- Stored as a `GENERATED ALWAYS AS (...) STORED` column with `setweight(..., 'A')` on `title` and `'B'` on `description`, PostgreSQL automatically maintains `search_vector` on every `INSERT`/`UPDATE`, eliminating `ILIKE '%...%'` sequential scans (54.54 ms → 4.69 ms) and ranking title matches above description matches via `ts_rank`.

### 3. How to read `EXPLAIN (ANALYZE, BUFFERS)` output
- **Scan type:** `Seq Scan` reads every table page; `Index Scan` reads matching index entries in sort order; `Bitmap Index Scan` + `Bitmap Heap Scan` combines multiple indexes (`BitmapAnd`) before reading heap pages once.
- **Actual time `a..b`:** `a` is milliseconds to first row; `b` is milliseconds to finish the node (`rows=` is actual rows emitted per loop).
- **Buffers `shared hit=`:** 8 KB pages found in Postgres shared buffer cache (reducing `5,928` buffers to `5` means ~1,185× less memory/IO traffic).
- **`Sort Method`:** seeing `Sort Method: top-N heapsort` disappear completely after adding a composite index means the index already delivers rows in the requested order.

### 4. Eliminating N+1 queries on the board
Loading 50 tasks and then fetching each assignee and comment count inside a loop issued 91 SQL queries (67.65 ms). Replacing that with `selectinload(Task.assignee)` plus a single `SELECT task_id, count(*) ... GROUP BY task_id` keeps board hydration at a constant number of SQL queries (3 data queries; 5 total including auth/RBAC) whether the project has 5 or 50,000 tasks.

## Interview Questions & Short Answers

1. **Why include `id` as a tiebreaker in keyset pagination (`(created_at, id) < (:v, :id)`)?**
   If multiple tasks share the exact same `created_at` (or `position`), paginating on `created_at` alone can skip or duplicate boundary rows. Pairing it with the unique primary key `id` guarantees a strict total order.

2. **Why choose `websearch_to_tsquery` over `to_tsquery` for user-supplied search input?**
   `to_tsquery` throws syntax errors on spaces, punctuation, or unmatched operators from user search boxes. `websearch_to_tsquery` safely parses natural queries (including `"quoted phrases"`, `-exclusions`, and `OR`) without syntax exceptions.

3. **When does `OFFSET` pagination fail even beyond latency?**
   If a new task is inserted while a user advances from page 1 to page 2, `OFFSET` shifts rows down and repeats the last item of page 1 at the top of page 2. Keyset cursors anchor on the boundary record itself, avoiding duplicates.

4. **Why store `search_vector` as a `GENERATED ALWAYS ... STORED` column instead of indexing an expression or updating it in Python?**
   A stored generated column cannot drift out of sync with `title` or `description` even under bulk SQL updates, and GIN only needs to read the pre-computed `tsvector` during queries and rechecks.

5. **Why does `ts_rank` need casting when used inside a keyset cursor?**
   `ts_rank` returns 32-bit `real`, whereas JSON/Python numbers bind as 64-bit float or `numeric`. Casting to `NUMERIC(12, 6)` ensures the serialized cursor matches the SQL comparison bit-for-bit.
