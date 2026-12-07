import asyncio
import uuid
from collections.abc import AsyncGenerator

from app.auth.passwords import hash_password
from app.auth.tokens import create_access_token
from app.core.config import Settings
from app.db.redis import get_redis
from app.db.session import create_session_factory, get_db
from app.main import create_app
from app.models.enums import ProjectRole, TaskStatus
from app.models.outbox import OutboxEvent
from app.models.project import Project, ProjectMember
from app.models.task import Task
from app.models.user import User
from app.services.tasks import move_task
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import delete, event, select
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession


async def _setup_project_users(
    client: AsyncClient,
    db_session: AsyncSession,
    settings: Settings,
    *,
    prefix: str,
) -> tuple[str, dict[str, tuple[User, str]]]:
    users: dict[str, tuple[User, str]] = {}
    for role_name in ("owner", "admin", "member", "viewer", "outsider"):
        user = User(
            email=f"{prefix}-{role_name}@example.com",
            name=role_name.title(),
            password_hash=hash_password("strong-password-123"),
        )
        db_session.add(user)
        await db_session.flush()
        token, _ = create_access_token(user.id, settings)
        users[role_name] = (user, token)
    await db_session.commit()

    owner_token = users["owner"][1]
    proj_resp = await client.post(
        "/projects",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"name": f"Tasks {prefix}"},
    )
    project_id: str = proj_resp.json()["id"]

    db_session.add_all(
        [
            ProjectMember(
                project_id=project_id,
                user_id=users["admin"][0].id,
                role=ProjectRole.ADMIN,
            ),
            ProjectMember(
                project_id=project_id,
                user_id=users["member"][0].id,
                role=ProjectRole.MEMBER,
            ),
            ProjectMember(
                project_id=project_id,
                user_id=users["viewer"][0].id,
                role=ProjectRole.VIEWER,
            ),
        ]
    )
    await db_session.commit()
    return project_id, users


async def test_task_crud_and_assignee_validation(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    project_id, users = await _setup_project_users(client, db_session, test_settings, prefix="crud")
    member_user, member_token = users["member"]
    viewer_token = users["viewer"][1]
    admin_token = users["admin"][1]
    outsider_user, outsider_token = users["outsider"]

    # Non-member assignee rejected with 422.
    bad_assign = await client.post(
        f"/projects/{project_id}/tasks",
        headers={"Authorization": f"Bearer {member_token}"},
        json={"title": "Invalid assign", "assignee_id": str(outsider_user.id)},
    )
    assert bad_assign.status_code == 422

    # Viewer cannot create tasks; outsider gets 404.
    assert (
        await client.post(
            f"/projects/{project_id}/tasks",
            headers={"Authorization": f"Bearer {viewer_token}"},
            json={"title": "Viewer task"},
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/projects/{project_id}/tasks",
            headers={"Authorization": f"Bearer {outsider_token}"},
            json={"title": "Outsider task"},
        )
    ).status_code == 404

    # Member creates task assigned to self.
    created_resp = await client.post(
        f"/projects/{project_id}/tasks",
        headers={"Authorization": f"Bearer {member_token}"},
        json={
            "title": "Design schema",
            "description": "Write migrations",
            "priority": "high",
            "assignee_id": str(member_user.id),
        },
    )
    assert created_resp.status_code == 201
    task = created_resp.json()
    task_id = task["id"]
    assert task["status"] == "todo"
    assert task["priority"] == "high"
    assert task["version"] == 1
    assert task["assignee_id"] == str(member_user.id)

    # Viewer can read task list and single task.
    listed = await client.get(
        f"/projects/{project_id}/tasks",
        headers={"Authorization": f"Bearer {viewer_token}"},
    )
    assert listed.status_code == 200
    assert [t["id"] for t in listed.json()["items"]] == [task_id]

    fetched = await client.get(
        f"/projects/{project_id}/tasks/{task_id}",
        headers={"Authorization": f"Bearer {viewer_token}"},
    )
    assert fetched.status_code == 200
    assert fetched.json()["title"] == "Design schema"

    # Updating to non-member assignee fails with 422.
    bad_patch = await client.patch(
        f"/projects/{project_id}/tasks/{task_id}",
        headers={
            "Authorization": f"Bearer {member_token}",
            "If-Match": '"1"',
        },
        json={"assignee_id": str(outsider_user.id)},
    )
    assert bad_patch.status_code == 422

    # Member cannot delete task (403); admin can delete task (204).
    assert (
        await client.delete(
            f"/projects/{project_id}/tasks/{task_id}",
            headers={"Authorization": f"Bearer {member_token}"},
        )
    ).status_code == 403
    assert (
        await client.delete(
            f"/projects/{project_id}/tasks/{task_id}",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
    ).status_code == 204
    assert (
        await client.get(
            f"/projects/{project_id}/tasks/{task_id}",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
    ).status_code == 404


async def test_optimistic_locking_etag_and_409_conflict(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    project_id, users = await _setup_project_users(client, db_session, test_settings, prefix="lock")
    member_token = users["member"][1]
    admin_token = users["admin"][1]

    create_resp = await client.post(
        f"/projects/{project_id}/tasks",
        headers={"Authorization": f"Bearer {member_token}"},
        json={"title": "Concurrent edit target"},
    )
    assert create_resp.status_code == 201
    assert create_resp.headers["etag"] == '"1"'
    task_id = create_resp.json()["id"]

    get_resp = await client.get(
        f"/projects/{project_id}/tasks/{task_id}",
        headers={"Authorization": f"Bearer {member_token}"},
    )
    assert get_resp.headers["etag"] == '"1"'

    # Missing If-Match -> 428; malformed If-Match -> 400.
    missing = await client.patch(
        f"/projects/{project_id}/tasks/{task_id}",
        headers={"Authorization": f"Bearer {member_token}"},
        json={"title": "Missing header"},
    )
    assert missing.status_code == 428

    malformed = await client.patch(
        f"/projects/{project_id}/tasks/{task_id}",
        headers={"Authorization": f"Bearer {member_token}", "If-Match": '"abc"'},
        json={"title": "Bad header"},
    )
    assert malformed.status_code == 400

    # First client wins with version 1 -> becomes version 2.
    win = await client.patch(
        f"/projects/{project_id}/tasks/{task_id}",
        headers={"Authorization": f"Bearer {member_token}", "If-Match": '"1"'},
        json={"title": "Updated by member"},
    )
    assert win.status_code == 200
    assert win.headers["etag"] == '"2"'
    assert win.json()["version"] == 2

    # Second client sending stale If-Match "1" receives 409 with current version 2.
    lose = await client.patch(
        f"/projects/{project_id}/tasks/{task_id}",
        headers={"Authorization": f"Bearer {admin_token}", "If-Match": '"1"'},
        json={"title": "Stale admin edit"},
    )
    assert lose.status_code == 409
    assert lose.headers["content-type"].startswith("application/problem+json")
    assert lose.headers["etag"] == '"2"'
    assert lose.json()["current"]["version"] == 2
    assert lose.json()["current"]["title"] == "Updated by member"


async def test_concurrent_task_updates_produce_one_200_and_one_409(
    db_engine: AsyncEngine,
    redis_client: Redis,
    test_settings: Settings,
) -> None:
    session_factory = create_session_factory(db_engine)
    owner_id = None
    project_id = None
    try:
        app = create_app(test_settings)
        app.state.redis = redis_client

        async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
            async with session_factory() as req_session:
                yield req_session

        async def override_get_redis() -> Redis:
            return redis_client

        app.dependency_overrides[get_db] = override_get_db
        app.dependency_overrides[get_redis] = override_get_redis

        async with session_factory() as setup_db:
            owner = User(
                email="conc-lock-owner@example.com",
                name="Lock Owner",
                password_hash=hash_password("strong-password-123"),
            )
            setup_db.add(owner)
            await setup_db.flush()
            owner_id = owner.id
            await setup_db.commit()

        token, _ = create_access_token(owner_id, test_settings)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as api:
            proj = await api.post(
                "/projects",
                headers={"Authorization": f"Bearer {token}"},
                json={"name": "Concurrent Lock"},
            )
            project_id = proj.json()["id"]
            task = await api.post(
                f"/projects/{project_id}/tasks",
                headers={"Authorization": f"Bearer {token}"},
                json={"title": "Race task"},
            )
            task_id = task.json()["id"]

        async def patch_title(title: str) -> int:
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url="https://test",
            ) as c:
                resp = await c.patch(
                    f"/projects/{project_id}/tasks/{task_id}",
                    headers={"Authorization": f"Bearer {token}", "If-Match": '"1"'},
                    json={"title": title},
                )
                return resp.status_code

        statuses = await asyncio.gather(patch_title("Winner A"), patch_title("Winner B"))
        assert sorted(statuses) == [200, 409]
    finally:
        async with session_factory() as cleanup_db:
            if project_id is not None:
                await cleanup_db.execute(
                    delete(OutboxEvent).where(
                        OutboxEvent.payload["project_id"].astext == str(project_id)
                    )
                )
                await cleanup_db.execute(delete(Project).where(Project.id == project_id))
            if owner_id is not None:
                await cleanup_db.execute(delete(User).where(User.id == owner_id))
            await cleanup_db.commit()


async def test_task_move_fractional_positions_and_1000_gap_splits(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    project_id, users = await _setup_project_users(client, db_session, test_settings, prefix="move")
    member_token = users["member"][1]
    viewer_token = users["viewer"][1]

    created_ids: list[str] = []
    for title in ("Task A", "Task B", "Task C", "Task D"):
        resp = await client.post(
            f"/projects/{project_id}/tasks",
            headers={"Authorization": f"Bearer {member_token}"},
            json={"title": title, "status": "todo"},
        )
        assert resp.status_code == 201
        created_ids.append(resp.json()["id"])

    id_a, id_b, id_c, id_d = created_ids

    # Viewer cannot move tasks (403); missing If-Match -> 428.
    assert (
        await client.post(
            f"/projects/{project_id}/tasks/{id_c}/move",
            headers={"Authorization": f"Bearer {viewer_token}", "If-Match": '"1"'},
            json={"status": "todo", "prev_task_id": id_a, "next_task_id": id_b},
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/projects/{project_id}/tasks/{id_c}/move",
            headers={"Authorization": f"Bearer {member_token}"},
            json={"status": "todo", "prev_task_id": id_a, "next_task_id": id_b},
        )
    ).status_code == 428

    # Move C between A and B -> [A, C, B, D].
    move_resp = await client.post(
        f"/projects/{project_id}/tasks/{id_c}/move",
        headers={"Authorization": f"Bearer {member_token}", "If-Match": '"1"'},
        json={"status": "todo", "prev_task_id": id_a, "next_task_id": id_b},
    )
    assert move_resp.status_code == 200
    assert move_resp.headers["etag"] == '"2"'
    assert move_resp.json()["position"] == "1500"

    listed = await client.get(
        f"/projects/{project_id}/tasks",
        headers={"Authorization": f"Bearer {member_token}"},
    )
    assert [t["id"] for t in listed.json()["items"]] == [id_a, id_c, id_b, id_d]

    # Now perform 1,000 consecutive moves into the exact gap right after A,
    # alternating C and D so every move halves the gap and triggers renormalization.
    project_uuid = uuid.UUID(project_id)
    versions = {uuid.UUID(id_c): 2, uuid.UUID(id_d): 1}
    first_after_a = uuid.UUID(id_c)
    moving = uuid.UUID(id_d)
    renorm_count = 0

    for _ in range(1000):
        moved_task, renormalized = await move_task(
            db_session,
            project_id=project_uuid,
            task_id=moving,
            expected_version=versions[moving],
            target_status=TaskStatus.TODO,
            prev_task_id=uuid.UUID(id_a),
            next_task_id=first_after_a,
        )
        versions[moving] = moved_task.version
        if renormalized:
            renorm_count += 1
        moving, first_after_a = first_after_a, moving

    assert renorm_count >= 25
    ordered = (
        (
            await db_session.execute(
                select(Task)
                .where(Task.project_id == project_uuid, Task.status == TaskStatus.TODO)
                .order_by(Task.position.asc(), Task.id.asc())
            )
        )
        .scalars()
        .all()
    )
    assert [t.id for t in ordered] == [
        uuid.UUID(id_a),
        first_after_a,
        moving,
        uuid.UUID(id_b),
    ]


async def test_full_text_search_stems_words_and_ranks_title_above_description(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    project_id, users = await _setup_project_users(client, db_session, test_settings, prefix="fts")
    member_token = users["member"][1]

    desc_match = (
        await client.post(
            f"/projects/{project_id}/tasks",
            headers={"Authorization": f"Bearer {member_token}"},
            json={
                "title": "Database cleanup",
                "description": "Make sure the background worker can run smoothly.",
            },
        )
    ).json()["id"]
    title_match = (
        await client.post(
            f"/projects/{project_id}/tasks",
            headers={"Authorization": f"Bearer {member_token}"},
            json={
                "title": "Run migration profiler",
                "description": "Measure execution timing.",
            },
        )
    ).json()["id"]
    await client.post(
        f"/projects/{project_id}/tasks",
        headers={"Authorization": f"Bearer {member_token}"},
        json={"title": "Unrelated styling tweak", "description": "Adjust button padding."},
    )

    resp = await client.get(
        f"/projects/{project_id}/tasks",
        headers={"Authorization": f"Bearer {member_token}"},
        params={"q": "running"},
    )
    assert resp.status_code == 200
    returned_ids = [t["id"] for t in resp.json()["items"]]
    assert returned_ids == [title_match, desc_match]


async def test_keyset_pagination_filters_and_constant_sql_query_count(
    client: AsyncClient,
    db_session: AsyncSession,
    db_engine: AsyncEngine,
    test_settings: Settings,
) -> None:
    project_small, users = await _setup_project_users(
        client, db_session, test_settings, prefix="keyset"
    )
    member_user, member_token = users["member"]
    owner_user, owner_token = users["owner"]

    project_large = (
        await client.post(
            "/projects",
            headers={"Authorization": f"Bearer {owner_token}"},
            json={"name": "Large Query Count Project"},
        )
    ).json()["id"]

    # Create 5 tasks in small project with assignees and comments.
    for idx in range(5):
        t = (
            await client.post(
                f"/projects/{project_small}/tasks",
                headers={"Authorization": f"Bearer {member_token}"},
                json={
                    "title": f"Small task {idx}",
                    "assignee_id": str(member_user.id if idx % 2 == 0 else owner_user.id),
                    "priority": "high" if idx < 2 else "low",
                },
            )
        ).json()
        await client.post(
            f"/tasks/{t['id']}/comments",
            headers={"Authorization": f"Bearer {member_token}"},
            json={"body": "Hydrated comment"},
        )

    # Create 60 tasks in large project (12x larger).
    for idx in range(60):
        t = (
            await client.post(
                f"/projects/{project_large}/tasks",
                headers={"Authorization": f"Bearer {owner_token}"},
                json={
                    "title": f"Large task {idx}",
                    "assignee_id": str(owner_user.id),
                    "priority": "urgent" if idx % 3 == 0 else "medium",
                },
            )
        ).json()
        if idx % 2 == 0:
            await client.post(
                f"/tasks/{t['id']}/comments",
                headers={"Authorization": f"Bearer {owner_token}"},
                json={"body": "Large comment"},
            )

    # Verify keyset pagination walks all 60 tasks with no duplicates or gaps.
    seen_ids: list[str] = []
    cursor: str | None = None
    while True:
        params: dict[str, str | int] = {"sort": "created_at", "limit": 17}
        if cursor is not None:
            params["cursor"] = cursor
        page_resp = await client.get(
            f"/projects/{project_large}/tasks",
            headers={"Authorization": f"Bearer {owner_token}"},
            params=params,
        )
        assert page_resp.status_code == 200
        page_data = page_resp.json()
        seen_ids.extend(item["id"] for item in page_data["items"])
        cursor = page_data["next_cursor"]
        if cursor is None:
            break

    assert len(seen_ids) == 60
    assert len(set(seen_ids)) == 60

    # Verify sort mismatch or malformed cursor yields 400.
    first_page = (
        await client.get(
            f"/projects/{project_large}/tasks",
            headers={"Authorization": f"Bearer {owner_token}"},
            params={"sort": "created_at", "limit": 10},
        )
    ).json()
    assert (
        await client.get(
            f"/projects/{project_large}/tasks",
            headers={"Authorization": f"Bearer {owner_token}"},
            params={"sort": "position", "cursor": first_page["next_cursor"]},
        )
    ).status_code == 400
    assert (
        await client.get(
            f"/projects/{project_large}/tasks",
            headers={"Authorization": f"Bearer {owner_token}"},
            params={"cursor": "not-base64-json"},
        )
    ).status_code == 400

    # Verify constant SQL query count regardless of task count (5 tasks vs 60 tasks).
    sql_counts: list[int] = []

    def count_queries(
        conn: Connection,
        cursor_obj: object,
        statement: str,
        parameters: object,
        context: object,
        executemany: bool,
    ) -> None:
        if statement.lstrip().upper().startswith("SELECT"):
            sql_counts[-1] += 1

    event.listen(db_engine.sync_engine, "before_cursor_execute", count_queries)
    try:
        sql_counts.append(0)
        small_resp = await client.get(
            f"/projects/{project_small}/tasks",
            headers={"Authorization": f"Bearer {member_token}"},
            params={"limit": 100},
        )
        assert small_resp.status_code == 200
        assert all(item["comment_count"] == 1 for item in small_resp.json()["items"])
        assert all(item["assignee"] is not None for item in small_resp.json()["items"])

        sql_counts.append(0)
        large_resp = await client.get(
            f"/projects/{project_large}/tasks",
            headers={"Authorization": f"Bearer {owner_token}"},
            params={"limit": 100},
        )
        assert large_resp.status_code == 200
        assert len(large_resp.json()["items"]) == 60
    finally:
        event.remove(db_engine.sync_engine, "before_cursor_execute", count_queries)

    assert sql_counts[0] == sql_counts[1] == 5


async def test_task_filters_sort_invalid_assignee_and_delete(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    project_id, users = await _setup_project_users(
        client, db_session, test_settings, prefix="taskgap"
    )
    owner_user, owner_token = users["owner"]
    member_user, member_token = users["member"]
    outsider_user, _ = users["outsider"]

    # Invalid non-member assignee -> 422
    bad_assign = await client.post(
        f"/projects/{project_id}/tasks",
        headers={"Authorization": f"Bearer {member_token}"},
        json={"title": "Invalid assignee card", "assignee_id": str(outsider_user.id)},
    )
    assert bad_assign.status_code == 422

    # Create multiple tasks across status/priority/assignee for filter & created_at sort pagination
    t1 = await client.post(
        f"/projects/{project_id}/tasks",
        headers={"Authorization": f"Bearer {member_token}"},
        json={
            "title": "Urgent in progress",
            "status": "in_progress",
            "priority": "urgent",
            "assignee_id": str(member_user.id),
        },
    )
    assert t1.status_code == 201
    t1_id = t1.json()["id"]

    t2 = await client.post(
        f"/projects/{project_id}/tasks",
        headers={"Authorization": f"Bearer {member_token}"},
        json={
            "title": "Second urgent in progress",
            "status": "in_progress",
            "priority": "urgent",
            "assignee_id": str(member_user.id),
        },
    )
    assert t2.status_code == 201

    t3 = await client.post(
        f"/projects/{project_id}/tasks",
        headers={"Authorization": f"Bearer {member_token}"},
        json={
            "title": "Done low task",
            "status": "done",
            "priority": "low",
            "assignee_id": str(owner_user.id),
        },
    )
    assert t3.status_code == 201

    filtered_p1 = await client.get(
        f"/projects/{project_id}/tasks",
        headers={"Authorization": f"Bearer {member_token}"},
        params={
            "status": "in_progress",
            "priority": "urgent",
            "assignee_id": str(member_user.id),
            "sort": "created_at",
            "limit": 1,
        },
    )
    assert filtered_p1.status_code == 200
    assert len(filtered_p1.json()["items"]) == 1
    next_cursor = filtered_p1.json()["next_cursor"]
    assert next_cursor is not None

    filtered_p2 = await client.get(
        f"/projects/{project_id}/tasks",
        headers={"Authorization": f"Bearer {member_token}"},
        params={
            "status": "in_progress",
            "priority": "urgent",
            "assignee_id": str(member_user.id),
            "sort": "created_at",
            "limit": 1,
            "cursor": next_cursor,
        },
    )
    assert filtered_p2.status_code == 200
    assert len(filtered_p2.json()["items"]) == 1
    assert filtered_p2.json()["items"][0]["id"] != filtered_p1.json()["items"][0]["id"]

    # Member cannot delete (403); Owner can delete (204)
    forbidden_del = await client.delete(
        f"/projects/{project_id}/tasks/{t1_id}",
        headers={"Authorization": f"Bearer {member_token}"},
    )
    assert forbidden_del.status_code == 403

    deleted = await client.delete(
        f"/projects/{project_id}/tasks/{t1_id}",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert deleted.status_code == 204
    missing = await client.get(
        f"/projects/{project_id}/tasks/{t1_id}",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert missing.status_code == 404
