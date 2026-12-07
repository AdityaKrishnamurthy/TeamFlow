import asyncio
import os
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import delete, select

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.auth.passwords import hash_password  # noqa: E402
from app.db.session import create_engine, create_session_factory  # noqa: E402
from app.models.activity import ActivityLog  # noqa: E402
from app.models.enums import ProjectRole, TaskPriority, TaskStatus  # noqa: E402
from app.models.invitation import Invitation  # noqa: E402
from app.models.outbox import OutboxEvent  # noqa: E402
from app.models.project import Project, ProjectMember  # noqa: E402
from app.models.task import Comment, Task  # noqa: E402
from app.models.user import User  # noqa: E402

DEMO_PROJECT_NAME = "TeamFlow Product Launch"


async def reset_demo_workspace() -> None:
    """Idempotently reset the public demo user, project, tasks, and sample comments."""
    demo_email = os.environ.get("DEMO_EMAIL", "demo@teamflow.local").strip().lower()
    demo_password = os.environ.get("DEMO_PASSWORD", "DemoPassword123!")

    engine = create_engine()
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as db:
            demo_user = (
                await db.execute(select(User).where(User.email == demo_email))
            ).scalar_one_or_none()
            if demo_user is None:
                demo_user = User(
                    email=demo_email,
                    name="Demo Owner",
                    password_hash=hash_password(demo_password),
                )
                db.add(demo_user)
            else:
                demo_user.password_hash = hash_password(demo_password)

            teammate = (
                await db.execute(select(User).where(User.email == "alex.demo@teamflow.local"))
            ).scalar_one_or_none()
            if teammate is None:
                teammate = User(
                    email="alex.demo@teamflow.local",
                    name="Alex Rivera",
                    password_hash=hash_password(demo_password),
                )
                db.add(teammate)

            await db.flush()

            old_projects = (
                (
                    await db.execute(
                        select(Project).where(
                            Project.owner_id == demo_user.id,
                            Project.name == DEMO_PROJECT_NAME,
                        )
                    )
                )
                .scalars()
                .all()
            )
            for proj in old_projects:
                await db.execute(delete(ActivityLog).where(ActivityLog.project_id == proj.id))
                await db.execute(delete(Invitation).where(Invitation.project_id == proj.id))
                await db.execute(delete(Task).where(Task.project_id == proj.id))
                await db.execute(delete(ProjectMember).where(ProjectMember.project_id == proj.id))
                await db.delete(proj)
            await db.execute(delete(OutboxEvent))
            await db.flush()

            project = Project(
                name=DEMO_PROJECT_NAME,
                description="Interactive demo board with role permissions, search, and live sync.",
                owner_id=demo_user.id,
            )
            db.add(project)
            await db.flush()

            db.add_all(
                [
                    ProjectMember(
                        project_id=project.id, user_id=demo_user.id, role=ProjectRole.OWNER
                    ),
                    ProjectMember(
                        project_id=project.id, user_id=teammate.id, role=ProjectRole.MEMBER
                    ),
                ]
            )

            now = datetime.now(UTC)
            seed_tasks = [
                Task(
                    project_id=project.id,
                    title="Finalize WebSocket reconnect backoff policy",
                    description="Cap exponential backoff at 15s and trigger silent refresh.",
                    status=TaskStatus.TODO,
                    priority=TaskPriority.HIGH,
                    assignee_id=demo_user.id,
                    due_date=now + timedelta(days=3),
                    position=Decimal("65536.0"),
                    created_by=demo_user.id,
                ),
                Task(
                    project_id=project.id,
                    title="Audit GIN full-text index hit rate on 200k rows",
                    description="Verify query latency under 10ms p95.",
                    status=TaskStatus.TODO,
                    priority=TaskPriority.MEDIUM,
                    assignee_id=teammate.id,
                    due_date=now + timedelta(days=5),
                    position=Decimal("131072.0"),
                    created_by=demo_user.id,
                ),
                Task(
                    project_id=project.id,
                    title="Add optimistic locking conflict banner to task drawer",
                    description="Preserve unsaved drafts when 409 Conflict occurs.",
                    status=TaskStatus.IN_PROGRESS,
                    priority=TaskPriority.URGENT,
                    assignee_id=demo_user.id,
                    due_date=now + timedelta(days=1),
                    position=Decimal("65536.0"),
                    created_by=demo_user.id,
                ),
                Task(
                    project_id=project.id,
                    title="Review Redis Lua token-bucket metrics",
                    description="Confirm Prometheus gauges and bounded route labels.",
                    status=TaskStatus.IN_REVIEW,
                    priority=TaskPriority.MEDIUM,
                    assignee_id=teammate.id,
                    position=Decimal("65536.0"),
                    created_by=teammate.id,
                ),
                Task(
                    project_id=project.id,
                    title="Ship transactional outbox worker with SKIP LOCKED",
                    description="Verified concurrent exactly-once delivery in CI.",
                    status=TaskStatus.DONE,
                    priority=TaskPriority.HIGH,
                    assignee_id=demo_user.id,
                    position=Decimal("65536.0"),
                    created_by=demo_user.id,
                ),
            ]
            db.add_all(seed_tasks)
            await db.flush()

            db.add(
                Comment(
                    task_id=seed_tasks[2].id,
                    author_id=teammate.id,
                    body=(
                        "Tested concurrent edits from two browser contexts — conflict banner works."
                    ),
                )
            )
            db.add(
                ActivityLog(
                    project_id=project.id,
                    actor_id=demo_user.id,
                    entity_type="project",
                    entity_id=project.id,
                    action="demo.reset",
                    meta={"task_count": len(seed_tasks)},
                )
            )
            await db.commit()
            print(f"Demo workspace reset cleanly for {demo_email} (project={project.id})")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(reset_demo_workspace())
