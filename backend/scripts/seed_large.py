"""Seed 50 projects, 200 users, 200,000 tasks, and 500,000 comments for perf testing."""

from __future__ import annotations

import argparse
import asyncio
import random
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from faker import Faker
from sqlalchemy import text

# Allow running directly via `uv run python scripts/seed_large.py`.
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.auth.passwords import hash_password  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.db.session import create_engine  # noqa: E402

NUM_USERS = 200
NUM_PROJECTS = 50
NUM_TASKS = 200_000
NUM_COMMENTS = 500_000
FLAGSHIP_PROJECT_TASKS = 50_000
BATCH_SIZE = 50_000

STATUSES = ("todo", "in_progress", "in_review", "done")
PRIORITIES = ("low", "medium", "high", "urgent")


async def seed_database(*, force: bool = False) -> None:
    """Populate PostgreSQL using asyncpg COPY for high-throughput seeding."""
    settings = get_settings()
    engine = create_engine(settings.database_url)
    fake = Faker()
    Faker.seed(42)
    rng = random.Random(42)

    started = time.perf_counter()
    try:
        async with engine.begin() as conn:
            existing_tasks = (await conn.execute(text("SELECT count(*) FROM tasks"))).scalar_one()
            if existing_tasks >= NUM_TASKS and not force:
                print(
                    f"Database already has {existing_tasks:,} tasks (>= {NUM_TASKS:,}); "
                    "skipping seed. Pass --force to truncate and reseed."
                )
                return

            if force or existing_tasks > 0:
                await conn.execute(
                    text(
                        "TRUNCATE TABLE comments, tasks, activity_logs, invitations, "
                        "project_members, projects, refresh_tokens, idempotency_keys, "
                        "outbox_events, users RESTART IDENTITY CASCADE"
                    )
                )

            raw_conn = await conn.get_raw_connection()
            pg_conn: Any = raw_conn.driver_connection
            base_time = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
            shared_hash = hash_password("seed-password-123")

            # Pre-generate vocabulary pools with Faker so 700k rows stay fast and realistic.
            # Keep search keywords selective (~1% of rows) for realistic full-text benchmarks.
            title_bank = [f"{fake.bs().capitalize()} #{i}" for i in range(1000)]
            selective_titles = [
                "Optimize running query plans",
                "Run migration latency audit",
                "Benchmark runner throughput",
            ]
            desc_bank = [fake.paragraph(nb_sentences=2) for _ in range(1000)]
            comment_bank = [fake.sentence(nb_words=10) for _ in range(1000)]

            # 1. Users
            user_ids = [uuid.uuid4() for _ in range(NUM_USERS)]
            user_records = [
                (
                    uid,
                    f"seeduser{idx}@teamflow.local",
                    fake.name(),
                    shared_hash,
                    base_time + timedelta(minutes=idx),
                    base_time + timedelta(minutes=idx),
                )
                for idx, uid in enumerate(user_ids)
            ]
            await pg_conn.copy_records_to_table(
                "users",
                records=user_records,
                columns=["id", "email", "name", "password_hash", "created_at", "updated_at"],
            )

            # 2. Projects + Memberships (10 members per project)
            project_ids = [uuid.uuid4() for _ in range(NUM_PROJECTS)]
            project_records = []
            member_records = []
            project_members_map: dict[uuid.UUID, list[uuid.UUID]] = {}

            for idx, pid in enumerate(project_ids):
                owner_id = user_ids[idx % NUM_USERS]
                created = base_time + timedelta(hours=idx)
                project_records.append(
                    (
                        pid,
                        "Flagship Scale Project" if idx == 0 else f"{fake.catch_phrase()} #{idx}",
                        fake.sentence(nb_words=12),
                        owner_id,
                        created,
                        created,
                    )
                )
                teammates = [owner_id]
                pool = [u for u in user_ids if u != owner_id]
                teammates.extend(rng.sample(pool, 9))
                project_members_map[pid] = teammates
                for m_idx, uid in enumerate(teammates):
                    role = "owner" if m_idx == 0 else ("admin" if m_idx == 1 else "member")
                    member_records.append((pid, uid, role, created, created))

            await pg_conn.copy_records_to_table(
                "projects",
                records=project_records,
                columns=["id", "name", "description", "owner_id", "created_at", "updated_at"],
            )
            await pg_conn.copy_records_to_table(
                "project_members",
                records=member_records,
                columns=["project_id", "user_id", "role", "created_at", "updated_at"],
            )

            # 3. Tasks: 50,000 in flagship project[0] + remaining 150,000 across projects[1..49]
            task_ids: list[uuid.UUID] = []
            task_project_map: list[uuid.UUID] = []
            remaining = NUM_TASKS - FLAGSHIP_PROJECT_TASKS
            per_other = remaining // (NUM_PROJECTS - 1)
            extra = remaining % (NUM_PROJECTS - 1)

            counts = [FLAGSHIP_PROJECT_TASKS] + [
                per_other + (1 if i < extra else 0) for i in range(NUM_PROJECTS - 1)
            ]

            task_batch: list[tuple[Any, ...]] = []
            col_counters: dict[tuple[uuid.UUID, str], int] = {}
            task_counter = 0

            for p_idx, pid in enumerate(project_ids):
                members = project_members_map[pid]
                for _ in range(counts[p_idx]):
                    tid = uuid.uuid4()
                    status = STATUSES[task_counter % 4]
                    priority = PRIORITIES[(task_counter // 4) % 4]
                    col_key = (pid, status)
                    pos_idx = col_counters.get(col_key, 0) + 1
                    col_counters[col_key] = pos_idx
                    position = Decimal(pos_idx * 1000)
                    assignee = (
                        members[task_counter % len(members)] if task_counter % 5 != 0 else None
                    )
                    creator = members[0]
                    ts = base_time + timedelta(seconds=task_counter)
                    due = (
                        ts + timedelta(days=(task_counter % 30) + 1)
                        if task_counter % 3 == 0
                        else None
                    )
                    if task_counter % 100 == 0:
                        title = selective_titles[(task_counter // 100) % len(selective_titles)]
                        desc = "Detailed trace for running database queries under concurrent load."
                    else:
                        title = title_bank[task_counter % len(title_bank)]
                        desc = desc_bank[task_counter % len(desc_bank)]

                    task_ids.append(tid)
                    task_project_map.append(pid)
                    task_batch.append(
                        (
                            tid,
                            pid,
                            title,
                            desc,
                            status,
                            priority,
                            assignee,
                            due,
                            position,
                            1,
                            creator,
                            ts,
                            ts,
                        )
                    )
                    task_counter += 1
                    if len(task_batch) >= BATCH_SIZE:
                        await pg_conn.copy_records_to_table(
                            "tasks",
                            records=task_batch,
                            columns=[
                                "id",
                                "project_id",
                                "title",
                                "description",
                                "status",
                                "priority",
                                "assignee_id",
                                "due_date",
                                "position",
                                "version",
                                "created_by",
                                "created_at",
                                "updated_at",
                            ],
                        )
                        task_batch.clear()

            if task_batch:
                await pg_conn.copy_records_to_table(
                    "tasks",
                    records=task_batch,
                    columns=[
                        "id",
                        "project_id",
                        "title",
                        "description",
                        "status",
                        "priority",
                        "assignee_id",
                        "due_date",
                        "position",
                        "version",
                        "created_by",
                        "created_at",
                        "updated_at",
                    ],
                )

            # 4. Comments: 500,000 distributed across tasks
            comment_batch: list[tuple[Any, ...]] = []
            for c_idx in range(NUM_COMMENTS):
                t_idx = c_idx % NUM_TASKS
                tid = task_ids[t_idx]
                pid = task_project_map[t_idx]
                members = project_members_map[pid]
                author = members[c_idx % len(members)]
                ts = base_time + timedelta(seconds=c_idx)
                comment_batch.append(
                    (
                        uuid.uuid4(),
                        tid,
                        author,
                        comment_bank[c_idx % len(comment_bank)],
                        None,
                        ts,
                        ts,
                    )
                )
                if len(comment_batch) >= BATCH_SIZE:
                    await pg_conn.copy_records_to_table(
                        "comments",
                        records=comment_batch,
                        columns=[
                            "id",
                            "task_id",
                            "author_id",
                            "body",
                            "edited_at",
                            "created_at",
                            "updated_at",
                        ],
                    )
                    comment_batch.clear()

            if comment_batch:
                await pg_conn.copy_records_to_table(
                    "comments",
                    records=comment_batch,
                    columns=[
                        "id",
                        "task_id",
                        "author_id",
                        "body",
                        "edited_at",
                        "created_at",
                        "updated_at",
                    ],
                )

            await conn.execute(text("ANALYZE"))

        elapsed = time.perf_counter() - started
        print(
            f"Seeded {NUM_USERS} users, {NUM_PROJECTS} projects, "
            f"{NUM_TASKS:,} tasks, {NUM_COMMENTS:,} comments in {elapsed:.2f}s."
        )
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed large TeamFlow dataset.")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Truncate existing tables and reseed from scratch.",
    )
    args = parser.parse_args()
    asyncio.run(seed_database(force=args.force))


if __name__ == "__main__":
    main()
