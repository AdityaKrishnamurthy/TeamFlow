# Query Performance Benchmarks — TeamFlow

Dataset seeded via `backend/scripts/seed_large.py` (`Faker` seed `42`, `asyncpg` `COPY`):
- **Users:** 200
- **Projects:** 50 (including `Flagship Scale Project` with 50,000 tasks)
- **Tasks:** 200,000
- **Comments:** 500,000

Environment: Docker Desktop PostgreSQL 16 (`postgres:16-alpine`) on Windows local host; timings measured over 11 iterations after 1 warm-up query (`bench_queries.py`).

## Summary (Before vs After Indexing)

| Query | Baseline p50 | After p50 | Speedup | Plan Change |
|---|---:|---:|---:|---|
| Q1: Search `q='running'` | 54.54 ms | 4.69 ms | **11.6×** | Parallel Seq Scan (`ILIKE`) → GIN Bitmap Index Scan (`ix_tasks_search_vector`) |
| Q2: Filter `priority='urgent'` sorted by `position` | 7.60 ms | 0.66 ms | **11.5×** | Parallel Seq Scan + Sort → Index Scan (`ix_tasks_project_priority_position`, 9 buffers) |
| Q3: Filter `assignee_id` newest-first | 4.67 ms | 0.57 ms | **8.2×** | BitmapAnd + Sort → Index Scan (`ix_tasks_project_assignee_created_at`, 15 buffers) |
| Q4: Page 500 pagination (`limit=20`, row 10,000) | 17.65 ms | 0.63 ms | **28.0×** | `OFFSET 10000` Seq Scan + Sort → Index Scan (`ix_tasks_project_created_at_id`, 5 buffers) |
| Q4a: Page 1 pagination (keyset reference) | — | 0.63 ms | **1.0× vs Page 500** | Index Scan (`ix_tasks_project_created_at_id`, 5 buffers — identical to Page 500) |
| Q5: Board page (50 tasks + assignee + comment counts) | 67.65 ms (91 SQL) | 3.44 ms (3 SQL) | **19.7×** | N+1 per-task loop → 3 batched SQL queries (`selectinload` + `GROUP BY`) |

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

---

## After Optimization (`--phase after`: GIN full-text, composite indexes, keyset cursor, batched hydration)

### Q1: Search `q='running'` (`search_vector @@ websearch_to_tsquery` + GIN + `ts_rank`)
- **p50:** `4.69 ms` | **p95:** `5.31 ms` | **SQL queries:** `1`
```text
Limit  (cost=5107.21..5107.26 rows=20 width=55) (actual time=3.016..3.019 rows=20 loops=1)
  Buffers: shared hit=1407
  ->  Sort  (cost=5107.21..5110.17 rows=1187 width=55) (actual time=3.015..3.017 rows=20 loops=1)
        Sort Key: (ts_rank(search_vector, '''run'''::tsquery)) DESC, id DESC
        Sort Method: top-N heapsort  Memory: 28kB
        Buffers: shared hit=1407
        ->  Bitmap Heap Scan on tasks  (cost=1653.11..5075.62 rows=1187 width=55) (actual time=2.138..2.878 rows=1200 loops=1)
              Recheck Cond: ((search_vector @@ '''run'''::tsquery) AND (project_id = 'bf8b1630-7c30-448d-a8ca-f93c22203a8b'::uuid))
              Heap Blocks: exact=1097
              Buffers: shared hit=1407
              ->  BitmapAnd  (cost=1653.11..1653.11 rows=1187 width=0) (actual time=2.032..2.033 rows=0 loops=1)
                    Buffers: shared hit=310
                    ->  Bitmap Index Scan on ix_tasks_search_vector  (cost=0.00..40.40 rows=4693 width=0) (actual time=0.647..0.647 rows=4800 loops=1)
                          Index Cond: (search_vector @@ '''run'''::tsquery)
                          Buffers: shared hit=6
                    ->  Bitmap Index Scan on ix_tasks_project_status_position  (cost=0.00..1611.87 rows=50593 width=0) (actual time=1.218..1.218 rows=50000 loops=1)
                          Index Cond: (project_id = 'bf8b1630-7c30-448d-a8ca-f93c22203a8b'::uuid)
                          Buffers: shared hit=304
Planning Time: 0.168 ms
Execution Time: 3.064 ms
```

### Q2: Filter `priority='urgent'` ordered by `position` (`ix_tasks_project_priority_position`)
- **p50:** `0.66 ms` | **p95:** `0.85 ms` | **SQL queries:** `1`
```text
Limit  (cost=0.42..49.73 rows=20 width=57) (actual time=0.013..0.018 rows=20 loops=1)
  Buffers: shared hit=9
  ->  Index Scan using ix_tasks_project_priority_position on tasks  (cost=0.42..31462.28 rows=12760 width=57) (actual time=0.012..0.016 rows=20 loops=1)
        Index Cond: ((project_id = 'bf8b1630-7c30-448d-a8ca-f93c22203a8b'::uuid) AND (priority = 'urgent'::task_priority))
        Buffers: shared hit=9
Planning Time: 0.057 ms
Execution Time: 0.032 ms
```

### Q3: Filter `assignee_id` newest-first (`ix_tasks_project_assignee_created_at`)
- **p50:** `0.57 ms` | **p95:** `0.80 ms` | **SQL queries:** `1`
```text
Limit  (cost=0.42..73.88 rows=20 width=59) (actual time=0.013..0.020 rows=20 loops=1)
  Buffers: shared hit=15
  ->  Index Scan using ix_tasks_project_assignee_created_at on tasks  (cost=0.42..5307.80 rows=1445 width=59) (actual time=0.012..0.018 rows=20 loops=1)
        Index Cond: ((project_id = 'bf8b1630-7c30-448d-a8ca-f93c22203a8b'::uuid) AND (assignee_id = '890cd087-7412-4d7d-aa18-1d910af4c770'::uuid))
        Buffers: shared hit=15
Planning Time: 0.076 ms
Execution Time: 0.032 ms
```

### Q4a & Q4: Page 1 vs Page 500 with keyset cursor (`ix_tasks_project_created_at_id`)
- **Page 1 p50:** `0.63 ms` | **p95:** `1.69 ms` | **DB exec:** `0.027 ms` | **Buffers:** `5`
- **Page 500 p50:** `0.63 ms` | **p95:** `0.79 ms` | **DB exec:** `0.031 ms` | **Buffers:** `5`
```text
Limit  (cost=0.42..53.38 rows=20 width=59) (actual time=0.013..0.017 rows=20 loops=1)
  Buffers: shared hit=5
  ->  Index Scan using ix_tasks_project_created_at_id on tasks  (cost=0.42..27322.87 rows=10318 width=59) (actual time=0.012..0.015 rows=20 loops=1)
        Index Cond: ((project_id = 'bf8b1630-7c30-448d-a8ca-f93c22203a8b'::uuid) AND (ROW(created_at, id) < ROW('2026-01-01 23:06:40+00'::timestamp with time zone, 'b4f33bc2-6654-49f0-af0b-161d41bb7428'::uuid)))
        Buffers: shared hit=5
Planning Time: 0.059 ms
Execution Time: 0.031 ms
```

### Q5: Board page (50 tasks + assignee + comment counts, batched hydration)
- **p50:** `3.44 ms` | **p95:** `20.29 ms` | **SQL queries:** `3` (`tasks` + `users WHERE id IN (...)` + `comments GROUP BY task_id`)

---

## End-to-End API Load Test (`k6`, 50 VUs, 30 s Mixed Workload)

Workload (`loadtest/board.js`) against `Flagship Scale Project` (50,000 project tasks inside a 200,000-task PostgreSQL 16 database, running in Docker Compose):
- **60%** `GET /projects/{id}/tasks?sort=position&limit=50`
- **20%** `GET /projects/{id}/tasks?q=migration&limit=20`
- **10%** `GET /projects/{id}/tasks?priority=urgent&limit=50`
- **10%** `POST /projects/{id}/tasks` with `Idempotency-Key`
- **Stages:** `5 s -> 20 VUs`, `20 s -> 50 VUs`, `5 s -> 0 VUs` (`sleep(0.05)` think time, read/write limits raised to `1,000,000/min` locally so DB/Python saturation is measured rather than the token bucket)

| Configuration | Throughput | Requests | Error Rate | p50 | p90 | p95 | p99 | Max |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Baseline (`1` Uvicorn worker, per-req Lua registration) | `123.11 req/s` | `3,718` | `0.00%` | `177.29 ms` | `285.39 ms` | `370.60 ms` | — | `899.79 ms` |
| Tuned (`4` Uvicorn workers, `--no-access-log`, cached Lua script) | **`326.20 req/s`** (**2.65×**) | `9,882` | `0.00%` | **`28.80 ms`** (**6.16×**) | `71.81 ms` | **`89.47 ms`** (**4.14×**) | `138.51 ms` | `240.52 ms` |

**Diagnosis & Bottleneck Fix:** SQL queries already ran in `< 5 ms`, so single-process Python CPU/event-loop queueing across 50 concurrent JSON serializations (~23 KB/response) plus redundant Uvicorn stdout formatting and per-request Redis `register_script` instantiation saturated one core (`p95 = 370.60 ms`, failing the `< 250 ms` SLO). Caching the registered Redis `AsyncScript` in `WeakKeyDictionary` (`backend/app/core/rate_limiter.py`) and scaling to 4 stateless Uvicorn worker processes with `--no-access-log` cut `p95` by **75.9%** (`370.60 ms -> 89.47 ms`) and boosted throughput **2.65×** (`123.11 -> 326.20 req/s`) with zero errors.

