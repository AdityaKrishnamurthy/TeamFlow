# Plan 007 — Search, filtering, cursor pagination, query performance

## Goal
Fast task search and listing at realistic scale, with **measured** proof that the indexes help. This produces a resume number.

## Concepts you will learn
Full-text search (`tsvector`, `tsquery`, ranking) · GIN vs B-tree indexes · generated columns · offset vs keyset pagination · `EXPLAIN (ANALYZE, BUFFERS)` · the N+1 query problem.

## Drift check
```bash
git log --oneline -5; cd backend && uv run pytest -q
```

## Scope
1. `scripts/seed_large.py`: 50 projects, 200 users, **200,000 tasks**, 500,000 comments (Faker, fixed seed, `COPY` or batched inserts).
2. **Baseline first:** `GET /projects/{id}/tasks?q=&status=&assignee=&priority=&sort=&cursor=&limit=` using `ILIKE` and `OFFSET`. Record `EXPLAIN ANALYZE` and timings for 5 representative queries in `docs/perf.md`.
3. Improve:
   - Generated column `search_vector` (title weighted A, description weighted B) + GIN index (migration).
   - `websearch_to_tsquery` + `ts_rank` ordering.
   - **Keyset pagination:** opaque base64 cursor of `(sort_value, id)`; `WHERE (sort_col, id) < (:v, :id)`.
   - Composite indexes matching the real filters.
   - `selectinload` to remove N+1 on assignees and comment counts.
4. Re-run the same 5 queries; record after-numbers next to the before-numbers.
5. Cursor pagination for the activity feed and comments.

## Steps
1. Seed script → `Add large dataset seed for performance testing`
2. Baseline + measurements → `Measure baseline search and pagination performance`
3. Full-text search → `Add full-text task search with a GIN index`
4. Keyset pagination + N+1 fixes → `Replace offset pagination with keyset cursors`
5. Results → `Document query plans before and after indexing`

## Acceptance criteria
- `docs/perf.md` shows before/after `EXPLAIN ANALYZE` (Seq Scan → index scan) and p50 timings per query.
- Page 500 of a 200k-task listing is about as fast as page 1 with cursors (numbers recorded).
- Search is ranked and stemmed ("running" matches "run") (tested).
- A board page issues a constant number of SQL queries regardless of task count (tested with a query counter).

## Verification
```bash
cd backend && uv run python scripts/seed_large.py && uv run pytest -q
```

## Notes to write
`docs/notes/007-performance.md`: why OFFSET gets slow, how GIN works at a high level, how to read EXPLAIN output.

## Completion record
- Status: Done
- Before/after numbers:
  - Seeded 200 users, 50 projects, 200,000 tasks, 500,000 comments in 31.02s (`scripts/seed_large.py`).
  - Q1 (`q='running'`): `54.54 ms` p50 (Parallel Seq Scan, 5,928 buffers) → `4.69 ms` p50 (GIN Bitmap Index Scan, 1,407 buffers) — **11.6× faster**.
  - Q2 (`priority='urgent'`): `7.60 ms` p50 (Parallel Seq Scan + Sort) → `0.66 ms` p50 (Index Scan `ix_tasks_project_priority_position`, 9 buffers) — **11.5× faster**.
  - Q3 (`assignee_id`): `4.67 ms` p50 (BitmapAnd + Sort) → `0.57 ms` p50 (Index Scan `ix_tasks_project_assignee_created_at`, 15 buffers) — **8.2× faster**.
  - Q4 (Page 500, row 10,000): `17.65 ms` p50 (`OFFSET 10000`) → `0.63 ms` p50 (`ix_tasks_project_created_at_id`, 5 buffers, matching Page 1 `0.63 ms`) — **28.0× faster**.
  - Q5 (Board 50 tasks + assignee + comment counts): `67.65 ms` (91 SQL queries) → `3.44 ms` (3 data SQL queries; constant 5 total HTTP queries verified across 5 vs 60 tasks).
  - `uv run pytest -q`: `98 passed in 30.62s`, `ruff check .` clean, `mypy app` clean.
- Commits:
  - `623d830` Add large dataset seed for performance testing
  - `ec62172` Measure baseline search and pagination performance
  - `1c556f8` Add full-text task search with a GIN index
  - `4a04e98` Replace offset pagination with keyset cursors
  - `Document query plans before and after indexing` (final step)
- Known limitations: None.
