"""Measure EXPLAIN (ANALYZE, BUFFERS) and latency percentiles on the 200k-task DB."""

from __future__ import annotations

import argparse
import asyncio
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402
from app.db.session import create_engine, create_session_factory  # noqa: E402
from app.models.project import Project  # noqa: E402
from app.models.task import Comment, Task  # noqa: E402
from app.models.user import User  # noqa: E402


@dataclass(slots=True)
class QueryBenchmarkResult:
    name: str
    p50_ms: float
    p95_ms: float
    sql_count: int
    plan_lines: list[str]


def _percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    idx = min(int(len(ordered) * pct), len(ordered) - 1)
    return ordered[idx]


async def _measure_sql(
    session: AsyncSession,
    *,
    name: str,
    sql: str,
    params: dict[str, object],
    runs: int = 11,
) -> QueryBenchmarkResult:
    # Warm-up once, then measure execution timings and capture EXPLAIN (ANALYZE, BUFFERS).
    await session.execute(text(sql), params)
    timings_ms: list[float] = []
    for _ in range(runs):
        t0 = time.perf_counter()
        res = await session.execute(text(sql), params)
        _ = res.fetchall()
        timings_ms.append((time.perf_counter() - t0) * 1000.0)

    plan_res = await session.execute(
        text(f"EXPLAIN (ANALYZE, BUFFERS) {sql}"),
        params,
    )
    plan_lines = [row[0] for row in plan_res.fetchall()]
    return QueryBenchmarkResult(
        name=name,
        p50_ms=statistics.median(timings_ms),
        p95_ms=_percentile(timings_ms, 0.95),
        sql_count=1,
        plan_lines=plan_lines,
    )


async def run_benchmarks(phase: str) -> None:
    settings = get_settings()
    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session:
            project_id = (
                await session.execute(
                    select(Project.id).where(Project.name == "Flagship Scale Project")
                )
            ).scalar_one()
            assignee_id = (
                await session.execute(
                    select(Task.assignee_id)
                    .where(Task.project_id == project_id, Task.assignee_id.is_not(None))
                    .limit(1)
                )
            ).scalar_one()

            results: list[QueryBenchmarkResult] = []

            if phase == "before":
                results.append(
                    await _measure_sql(
                        session,
                        name="Q1: Search q='running' (ILIKE)",
                        sql=(
                            "SELECT id, title FROM tasks "
                            "WHERE project_id = :pid "
                            "AND (title ILIKE :pat OR description ILIKE :pat) "
                            "ORDER BY created_at DESC, id DESC LIMIT 20"
                        ),
                        params={"pid": project_id, "pat": "%running%"},
                    )
                )
                results.append(
                    await _measure_sql(
                        session,
                        name="Q2: Filter priority='urgent' ordered by position",
                        sql=(
                            "SELECT id, title, position FROM tasks "
                            "WHERE project_id = :pid AND priority = 'urgent' "
                            "ORDER BY position ASC, id ASC LIMIT 20"
                        ),
                        params={"pid": project_id},
                    )
                )
                results.append(
                    await _measure_sql(
                        session,
                        name="Q3: Filter assignee_id newest-first",
                        sql=(
                            "SELECT id, title, created_at FROM tasks "
                            "WHERE project_id = :pid AND assignee_id = :aid "
                            "ORDER BY created_at DESC, id DESC LIMIT 20"
                        ),
                        params={"pid": project_id, "aid": assignee_id},
                    )
                )
                results.append(
                    await _measure_sql(
                        session,
                        name="Q4: Page 500 pagination (OFFSET 10000)",
                        sql=(
                            "SELECT id, title, created_at FROM tasks "
                            "WHERE project_id = :pid "
                            "ORDER BY created_at DESC, id DESC LIMIT 20 OFFSET 10000"
                        ),
                        params={"pid": project_id},
                    )
                )
                # Q5 baseline: simulate N+1 hydration for 50 tasks (1 + 50 assignees + 50 counts).
                t_q5: list[float] = []
                q5_sql_count = 0
                for _ in range(7):
                    q5_sql_count = 0
                    t0 = time.perf_counter()
                    tasks_50 = (
                        (
                            await session.execute(
                                select(Task)
                                .where(Task.project_id == project_id)
                                .order_by(Task.position.asc(), Task.id.asc())
                                .limit(50)
                            )
                        )
                        .scalars()
                        .all()
                    )
                    q5_sql_count += 1
                    for t in tasks_50:
                        if t.assignee_id is not None:
                            await session.execute(select(User.name).where(User.id == t.assignee_id))
                            q5_sql_count += 1
                        await session.execute(
                            select(func.count()).select_from(Comment).where(Comment.task_id == t.id)
                        )
                        q5_sql_count += 1
                    t_q5.append((time.perf_counter() - t0) * 1000.0)
                results.append(
                    QueryBenchmarkResult(
                        name="Q5: Board page 50 tasks + assignee + comment counts (N+1)",
                        p50_ms=statistics.median(t_q5),
                        p95_ms=_percentile(t_q5, 0.95),
                        sql_count=q5_sql_count,
                        plan_lines=["Application N+1 loop: 1 task query + per-task queries"],
                    )
                )
            else:
                # Find the exact keyset boundary at row 10,000 for fair page-500 comparison.
                row_10000 = (
                    await session.execute(
                        text(
                            "SELECT created_at, id FROM tasks "
                            "WHERE project_id = :pid "
                            "ORDER BY created_at DESC, id DESC OFFSET 9999 LIMIT 1"
                        ),
                        {"pid": project_id},
                    )
                ).one()
                cursor_ts, cursor_id = row_10000

                results.append(
                    await _measure_sql(
                        session,
                        name="Q1: Search q='running' (tsvector + GIN + ts_rank)",
                        sql=(
                            "SELECT id, title, "
                            "ts_rank(search_vector, websearch_to_tsquery('english', :q)) AS rnk "
                            "FROM tasks "
                            "WHERE project_id = :pid "
                            "AND search_vector @@ websearch_to_tsquery('english', :q) "
                            "ORDER BY rnk DESC, id DESC LIMIT 20"
                        ),
                        params={"pid": project_id, "q": "running"},
                    )
                )
                results.append(
                    await _measure_sql(
                        session,
                        name="Q2: Filter priority='urgent' ordered by position (composite idx)",
                        sql=(
                            "SELECT id, title, position FROM tasks "
                            "WHERE project_id = :pid AND priority = 'urgent' "
                            "ORDER BY position ASC, id ASC LIMIT 20"
                        ),
                        params={"pid": project_id},
                    )
                )
                results.append(
                    await _measure_sql(
                        session,
                        name="Q3: Filter assignee_id newest-first (composite idx)",
                        sql=(
                            "SELECT id, title, created_at FROM tasks "
                            "WHERE project_id = :pid AND assignee_id = :aid "
                            "ORDER BY created_at DESC, id DESC LIMIT 20"
                        ),
                        params={"pid": project_id, "aid": assignee_id},
                    )
                )
                results.append(
                    await _measure_sql(
                        session,
                        name="Q4a: Page 1 pagination (keyset baseline)",
                        sql=(
                            "SELECT id, title, created_at FROM tasks "
                            "WHERE project_id = :pid "
                            "ORDER BY created_at DESC, id DESC LIMIT 20"
                        ),
                        params={"pid": project_id},
                    )
                )
                results.append(
                    await _measure_sql(
                        session,
                        name="Q4: Page 500 pagination (keyset cursor at row 10,000)",
                        sql=(
                            "SELECT id, title, created_at FROM tasks "
                            "WHERE project_id = :pid "
                            "AND (created_at, id) < (:cts, :cid) "
                            "ORDER BY created_at DESC, id DESC LIMIT 20"
                        ),
                        params={"pid": project_id, "cts": cursor_ts, "cid": cursor_id},
                    )
                )
                # Q5 after: batched hydration (1 tasks + 1 assignees IN + 1 comment GROUP BY).
                t_q5_after: list[float] = []
                for _ in range(11):
                    t0 = time.perf_counter()
                    tasks_50 = (
                        (
                            await session.execute(
                                select(Task)
                                .where(Task.project_id == project_id)
                                .order_by(Task.position.asc(), Task.id.asc())
                                .limit(50)
                            )
                        )
                        .scalars()
                        .all()
                    )
                    tids = [t.id for t in tasks_50]
                    aids = list({t.assignee_id for t in tasks_50 if t.assignee_id is not None})
                    if aids:
                        await session.execute(select(User).where(User.id.in_(aids)))
                    if tids:
                        await session.execute(
                            select(Comment.task_id, func.count())
                            .where(Comment.task_id.in_(tids))
                            .group_by(Comment.task_id)
                        )
                    t_q5_after.append((time.perf_counter() - t0) * 1000.0)
                results.append(
                    QueryBenchmarkResult(
                        name="Q5: Board page 50 tasks + assignee + comment counts (batched)",
                        p50_ms=statistics.median(t_q5_after),
                        p95_ms=_percentile(t_q5_after, 0.95),
                        sql_count=3,
                        plan_lines=["Batched hydration: 3 SQL queries (tasks, users IN, counts)"],
                    )
                )

            print(f"=== BENCHMARK PHASE: {phase.upper()} ===")
            for res in results:
                print(
                    f"\n[{res.name}] p50={res.p50_ms:.2f} ms | "
                    f"p95={res.p95_ms:.2f} ms | sql_queries={res.sql_count}"
                )
                for line in res.plan_lines:
                    print(f"  {line}")
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark TeamFlow query plans.")
    parser.add_argument("--phase", choices=["before", "after"], required=True)
    args = parser.parse_args()
    asyncio.run(run_benchmarks(args.phase))


if __name__ == "__main__":
    main()
