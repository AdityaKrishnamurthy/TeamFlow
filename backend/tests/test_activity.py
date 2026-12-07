from app.core.config import Settings
from app.models.activity import ActivityLog
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_tasks import _setup_project_users


async def test_activity_feed_records_compact_diffs_newest_first(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    project_id, users = await _setup_project_users(client, db_session, test_settings, prefix="act")
    owner_token = users["owner"][1]
    member_token = users["member"][1]
    viewer_token = users["viewer"][1]
    outsider_token = users["outsider"][1]

    created = await client.post(
        f"/projects/{project_id}/tasks",
        headers={"Authorization": f"Bearer {member_token}"},
        json={"title": "Initial Title", "priority": "medium"},
    )
    task_id = created.json()["id"]

    updated = await client.patch(
        f"/projects/{project_id}/tasks/{task_id}",
        headers={"Authorization": f"Bearer {member_token}", "If-Match": '"1"'},
        json={"title": "Renamed Title", "priority": "urgent"},
    )
    assert updated.status_code == 200

    moved = await client.post(
        f"/projects/{project_id}/tasks/{task_id}/move",
        headers={"Authorization": f"Bearer {member_token}", "If-Match": '"2"'},
        json={"status": "done"},
    )
    assert moved.status_code == 200

    cmt = await client.post(
        f"/tasks/{task_id}/comments",
        headers={"Authorization": f"Bearer {member_token}"},
        json={"body": "Shipped!"},
    )
    cmt_id = cmt.json()["id"]

    await client.patch(
        f"/comments/{cmt_id}",
        headers={"Authorization": f"Bearer {member_token}"},
        json={"body": "Shipped and verified!"},
    )
    await client.delete(
        f"/comments/{cmt_id}",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    await client.delete(
        f"/projects/{project_id}/tasks/{task_id}",
        headers={"Authorization": f"Bearer {owner_token}"},
    )

    # Outsider gets 404; viewer can read newest-first activity feed.
    assert (
        await client.get(
            f"/projects/{project_id}/activity",
            headers={"Authorization": f"Bearer {outsider_token}"},
        )
    ).status_code == 404

    feed_resp = await client.get(
        f"/projects/{project_id}/activity",
        headers={"Authorization": f"Bearer {viewer_token}"},
    )
    assert feed_resp.status_code == 200
    feed_items = feed_resp.json()["items"]
    actions = [row["action"] for row in feed_items]
    assert actions == [
        "task.deleted",
        "comment.deleted",
        "comment.updated",
        "comment.created",
        "task.moved",
        "task.updated",
        "task.created",
        "project.created",
    ]
    rows_by_action = {row["action"]: row for row in feed_items}
    assert rows_by_action["task.updated"]["metadata"] == {
        "title": ["Initial Title", "Renamed Title"],
        "priority": ["medium", "urgent"],
    }
    assert rows_by_action["task.moved"]["metadata"]["status"] == ["todo", "done"]


async def test_failed_task_update_writes_no_activity_row(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    project_id, users = await _setup_project_users(
        client, db_session, test_settings, prefix="actfail"
    )
    member_token = users["member"][1]
    outsider_id = str(users["outsider"][0].id)

    created = await client.post(
        f"/projects/{project_id}/tasks",
        headers={"Authorization": f"Bearer {member_token}"},
        json={"title": "Atomic check"},
    )
    task_id = created.json()["id"]

    # Succeed once so current version becomes 2.
    ok = await client.patch(
        f"/projects/{project_id}/tasks/{task_id}",
        headers={"Authorization": f"Bearer {member_token}", "If-Match": '"1"'},
        json={"title": "Atomic v2"},
    )
    assert ok.status_code == 200

    count_before = (
        await db_session.execute(
            select(func.count())
            .select_from(ActivityLog)
            .where(ActivityLog.project_id == project_id)
        )
    ).scalar_one()

    # Stale version 409 and invalid assignee 422 must write zero activity rows.
    conflict = await client.patch(
        f"/projects/{project_id}/tasks/{task_id}",
        headers={"Authorization": f"Bearer {member_token}", "If-Match": '"1"'},
        json={"title": "Should fail"},
    )
    assert conflict.status_code == 409

    invalid_assignee = await client.patch(
        f"/projects/{project_id}/tasks/{task_id}",
        headers={"Authorization": f"Bearer {member_token}", "If-Match": '"2"'},
        json={"assignee_id": outsider_id},
    )
    assert invalid_assignee.status_code == 422

    count_after = (
        await db_session.execute(
            select(func.count())
            .select_from(ActivityLog)
            .where(ActivityLog.project_id == project_id)
        )
    ).scalar_one()
    assert count_after == count_before


async def test_viewer_cannot_create_edit_move_or_delete_tasks(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    project_id, users = await _setup_project_users(
        client, db_session, test_settings, prefix="viewermatrix"
    )
    member_token = users["member"][1]
    viewer_token = users["viewer"][1]

    created = await client.post(
        f"/projects/{project_id}/tasks",
        headers={"Authorization": f"Bearer {member_token}"},
        json={"title": "Protected Task"},
    )
    task_id = created.json()["id"]

    assert (
        await client.post(
            f"/projects/{project_id}/tasks",
            headers={"Authorization": f"Bearer {viewer_token}"},
            json={"title": "Viewer Create"},
        )
    ).status_code == 403
    assert (
        await client.patch(
            f"/projects/{project_id}/tasks/{task_id}",
            headers={"Authorization": f"Bearer {viewer_token}", "If-Match": '"1"'},
            json={"title": "Viewer Edit"},
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/projects/{project_id}/tasks/{task_id}/move",
            headers={"Authorization": f"Bearer {viewer_token}", "If-Match": '"1"'},
            json={"status": "done"},
        )
    ).status_code == 403
    assert (
        await client.delete(
            f"/projects/{project_id}/tasks/{task_id}",
            headers={"Authorization": f"Bearer {viewer_token}"},
        )
    ).status_code == 403


async def test_activity_cursor_pagination(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    project_id, users = await _setup_project_users(
        client, db_session, test_settings, prefix="actpage"
    )
    member_token = users["member"][1]

    for idx in range(5):
        await client.post(
            f"/projects/{project_id}/tasks",
            headers={"Authorization": f"Bearer {member_token}"},
            json={"title": f"Task #{idx}"},
        )

    all_items: list[str] = []
    cursor: str | None = None
    while True:
        params: dict[str, str | int] = {"limit": 2}
        if cursor is not None:
            params["cursor"] = cursor
        page = (
            await client.get(
                f"/projects/{project_id}/activity",
                headers={"Authorization": f"Bearer {member_token}"},
                params=params,
            )
        ).json()
        all_items.extend(row["id"] for row in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break

    assert len(all_items) == 6
    assert len(set(all_items)) == 6
