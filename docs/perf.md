# Query Performance Benchmarks — TeamFlow

Dataset seeded via `backend/scripts/seed_large.py` (`Faker` seed `42`, `asyncpg` `COPY`):
- **Users:** 200
- **Projects:** 50 (including `Flagship Scale Project` with 50,000 tasks)
- **Tasks:** 200,000
- **Comments:** 500,000

Environment: Docker Desktop PostgreSQL 16 (`postgres:16-alpine`) on Windows local host; timings measured over 11 iterations after 1 warm-up query (`bench_queries.py`).

## Summary (Before vs After Indexing)

| Query | Baseline p50 | After p50 | Speedup / Change | Plan Change |
|---|---:|---:|---:|---|
| Q1: Search `q='running'` | 54.54 ms | _pending Step 3_ | — | Parallel Seq Scan (`ILIKE`) → GIN index scan |
| Q2: Filter `priority='urgent'` sorted by `position` | 7.60 ms | _pending Step 4_ | — | Parallel Seq Scan + Sort → composite index |
| Q3: Filter `assignee_id` newest-first | 4.67 ms | _pending Step 4_ | — | BitmapAnd + Sort → composite index |
| Q4: Page 500 pagination (`limit=20`, row 10,000) | 17.65 ms | _pending Step 4_ | — | `OFFSET 10000` Seq Scan + Sort → keyset cursor |
| Q5: Board page (50 tasks + assignee + comment counts) | 67.65 ms (91 SQL) | _pending Step 4_ | — | N+1 loop → 3 batched SQL queries |

---

## Baseline (`--phase before`: `ILIKE`, `OFFSET`, unindexed filters, N+1)

### Q1: Search `q='running'` (`ILIKE '%running%'`)
- **p50:** `54.54 ms` | **p95:** `56.23 ms` | **SQL queries:** `1`
```text
Limit  (cost=8303.67..8306.01 rows=20 width=59) (actual time=23.481..26.070 rows=20 loops=1)
  Buffers: shared hit=5928
  ->  Gather Merge  (cost=8303.67..8367.85 rows=550 width=59) (actual time=23.480..26.067 rows=20 loops=1)
        Workers Planned: 2
        Workers Launched: 2
        Buffers: shared hit=5928
        ->  Sort  (cost=7303.65..7304.34 rows=275 width=59) (actual time=21.455..21.457 rows=16 loops=3)
              Sort Key: created_at DESC, id DESC
              Sort Method: top-N heapsort  Memory: 30kB
              Buffers: shared hit=5928
              ->  Parallel Seq Scan on tasks  (cost=0.00..7296.33 rows=275 width=59) (actual time=0.061..21.306 rows=167 loops=3)
                    Filter: ((project_id = 'bf8b1630-7c30-448d-a8ca-f93c22203a8b'::uuid) AND (((title)::text ~~* '%running%'::text) OR (description ~~* '%running%'::text)))
                    Rows Removed by Filter: 66500
                    Buffers: shared hit=5838
Planning Time: 0.246 ms
Execution Time: 26.106 ms
```

### Q2: Filter `priority='urgent'` ordered by `position`
- **p50:** `7.60 ms` | **p95:** `11.81 ms` | **SQL queries:** `1`
```text
Limit  (cost=8227.75..8230.08 rows=20 width=57) (actual time=9.484..12.641 rows=20 loops=1)
  Buffers: shared hit=5924
  ->  Gather Merge  (cost=8227.75..9453.07 rows=10502 width=57) (actual time=9.483..12.637 rows=20 loops=1)
        Workers Planned: 2
        Workers Launched: 2
        Buffers: shared hit=5924
        ->  Sort  (cost=7227.73..7240.85 rows=5251 width=57) (actual time=7.415..7.416 rows=20 loops=3)
              Sort Key: "position", id
              Sort Method: top-N heapsort  Memory: 27kB
              Buffers: shared hit=5924
              ->  Parallel Seq Scan on tasks  (cost=0.00..7088.00 rows=5251 width=57) (actual time=0.008..6.849 rows=4167 loops=3)
                    Filter: ((project_id = 'bf8b1630-7c30-448d-a8ca-f93c22203a8b'::uuid) AND (priority = 'urgent'::task_priority))
                    Rows Removed by Filter: 62500
                    Buffers: shared hit=5838
Planning Time: 0.062 ms
Execution Time: 12.666 ms
```

### Q3: Filter `assignee_id` newest-first
- **p50:** `4.67 ms` | **p95:** `5.34 ms` | **SQL queries:** `1`
```text
Limit  (cost=5855.93..5855.98 rows=20 width=59) (actual time=3.550..3.553 rows=20 loops=1)
  Buffers: shared hit=1923
  ->  Sort  (cost=5855.93..5859.48 rows=1418 width=59) (actual time=3.549..3.551 rows=20 loops=1)
        Sort Key: created_at DESC, id DESC
        Sort Method: top-N heapsort  Memory: 30kB
        Buffers: shared hit=1923
        ->  Bitmap Heap Scan on tasks  (cost=2503.48..5818.20 rows=1418 width=59) (actual time=1.612..2.873 rows=5000 loops=1)
              Recheck Cond: ((assignee_id = '890cd087-7412-4d7d-aa18-1d910af4c770'::uuid) AND (project_id = 'bf8b1630-7c30-448d-a8ca-f93c22203a8b'::uuid))
              Heap Blocks: exact=1433
              Buffers: shared hit=1923
              ->  BitmapAnd  (cost=2503.48..2503.48 rows=1418 width=0) (actual time=1.478..1.479 rows=0 loops=1)
                    Buffers: shared hit=490
                    ->  Bitmap Index Scan on ix_tasks_assignee_id  (cost=0.00..66.80 rows=5667 width=0) (actual time=0.242..0.242 rows=5613 loops=1)
                          Index Cond: (assignee_id = '890cd087-7412-4d7d-aa18-1d910af4c770'::uuid)
                    ->  Bitmap Index Scan on ix_tasks_project_status_position  (cost=0.00..2435.72 rows=50040 width=0) (actual time=1.187..1.187 rows=50000 loops=1)
                          Index Cond: (project_id = 'bf8b1630-7c30-448d-a8ca-f93c22203a8b'::uuid)
Planning Time: 0.069 ms
Execution Time: 3.599 ms
```

### Q4: Page 500 pagination (`OFFSET 10000`)
- **p50:** `17.65 ms` | **p95:** `18.05 ms` | **SQL queries:** `1`
```text
Limit  (cost=10536.23..10538.57 rows=20 width=59) (actual time=13.922..16.516 rows=20 loops=1)
  Buffers: shared hit=5928
  ->  Gather Merge  (cost=9369.48..14234.82 rows=41700 width=59) (actual time=12.515..16.269 rows=10020 loops=1)
        Workers Planned: 2
        Workers Launched: 2
        Buffers: shared hit=5928
        ->  Sort  (cost=8369.46..8421.59 rows=20850 width=59) (actual time=9.562..9.718 rows=3634 loops=3)
              Sort Key: created_at DESC, id DESC
              Sort Method: top-N heapsort  Memory: 3269kB
              Buffers: shared hit=5928
              ->  Parallel Seq Scan on tasks  (cost=0.00..6879.67 rows=20850 width=59) (actual time=0.009..5.783 rows=16667 loops=3)
                    Filter: (project_id = 'bf8b1630-7c30-448d-a8ca-f93c22203a8b'::uuid)
                    Rows Removed by Filter: 50000
                    Buffers: shared hit=5838
Planning Time: 0.065 ms
Execution Time: 16.661 ms
```

### Q5: Board page (50 tasks + assignee + comment counts, N+1)
- **p50:** `67.65 ms` | **p95:** `90.68 ms` | **SQL queries:** `91`
- Sequential per-task queries (`1` task page + `40` assignee lookups + `50` comment `COUNT(*)` queries).
