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
- Status: In progress
- Before/after numbers:
- Commits:
- Known limitations:
