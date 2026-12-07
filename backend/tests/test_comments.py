from app.core.config import Settings
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_tasks import _setup_project_users


async def test_comments_crud_and_author_permissions(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    project_id, users = await _setup_project_users(client, db_session, test_settings, prefix="cmt")
    owner_token = users["owner"][1]
    admin_token = users["admin"][1]
    member_token = users["member"][1]
    viewer_token = users["viewer"][1]
    outsider_token = users["outsider"][1]

    task_resp = await client.post(
        f"/projects/{project_id}/tasks",
        headers={"Authorization": f"Bearer {member_token}"},
        json={"title": "Task with comments"},
    )
    task_id = task_resp.json()["id"]

    # Viewer cannot create; outsider gets 404.
    assert (
        await client.post(
            f"/tasks/{task_id}/comments",
            headers={"Authorization": f"Bearer {viewer_token}"},
            json={"body": "Viewer comment"},
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/tasks/{task_id}/comments",
            headers={"Authorization": f"Bearer {outsider_token}"},
            json={"body": "Outsider comment"},
        )
    ).status_code == 404

    # Owner and member each create a comment.
    owner_cmt = await client.post(
        f"/tasks/{task_id}/comments",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"body": "Owner note"},
    )
    assert owner_cmt.status_code == 201
    owner_cmt_id = owner_cmt.json()["id"]
    assert owner_cmt.json()["edited_at"] is None

    member_cmt = await client.post(
        f"/tasks/{task_id}/comments",
        headers={"Authorization": f"Bearer {member_token}"},
        json={"body": "Member note"},
    )
    assert member_cmt.status_code == 201
    member_cmt_id = member_cmt.json()["id"]

    # Viewer can read comments chronologically.
    listed = await client.get(
        f"/tasks/{task_id}/comments",
        headers={"Authorization": f"Bearer {viewer_token}"},
    )
    assert listed.status_code == 200
    assert [c["id"] for c in listed.json()["items"]] == [owner_cmt_id, member_cmt_id]

    # Member can edit own comment, but not owner's comment.
    edited = await client.patch(
        f"/comments/{member_cmt_id}",
        headers={"Authorization": f"Bearer {member_token}"},
        json={"body": "Member note edited"},
    )
    assert edited.status_code == 200
    assert edited.json()["body"] == "Member note edited"
    assert edited.json()["edited_at"] is not None

    assert (
        await client.patch(
            f"/comments/{owner_cmt_id}",
            headers={"Authorization": f"Bearer {member_token}"},
            json={"body": "Tampered"},
        )
    ).status_code == 403

    # Admin cannot edit owner's comment, and member cannot delete owner's comment.
    assert (
        await client.patch(
            f"/comments/{owner_cmt_id}",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"body": "Admin edit"},
        )
    ).status_code == 403
    assert (
        await client.delete(
            f"/comments/{owner_cmt_id}",
            headers={"Authorization": f"Bearer {member_token}"},
        )
    ).status_code == 403

    # Member can delete own comment; admin can delete owner's comment; outsider gets 404.
    assert (
        await client.delete(
            f"/comments/{owner_cmt_id}",
            headers={"Authorization": f"Bearer {outsider_token}"},
        )
    ).status_code == 404
    assert (
        await client.delete(
            f"/comments/{member_cmt_id}",
            headers={"Authorization": f"Bearer {member_token}"},
        )
    ).status_code == 204
    assert (
        await client.delete(
            f"/comments/{owner_cmt_id}",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
    ).status_code == 204


async def test_comments_cursor_pagination(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    project_id, users = await _setup_project_users(
        client, db_session, test_settings, prefix="cmtpage"
    )
    member_token = users["member"][1]
    task_id = (
        await client.post(
            f"/projects/{project_id}/tasks",
            headers={"Authorization": f"Bearer {member_token}"},
            json={"title": "Paginated comments"},
        )
    ).json()["id"]

    created_ids: list[str] = []
    for idx in range(5):
        resp = await client.post(
            f"/tasks/{task_id}/comments",
            headers={"Authorization": f"Bearer {member_token}"},
            json={"body": f"Comment #{idx}"},
        )
        created_ids.append(resp.json()["id"])

    p1 = (
        await client.get(
            f"/tasks/{task_id}/comments",
            headers={"Authorization": f"Bearer {member_token}"},
            params={"limit": 2},
        )
    ).json()
    p2 = (
        await client.get(
            f"/tasks/{task_id}/comments",
            headers={"Authorization": f"Bearer {member_token}"},
            params={"limit": 2, "cursor": p1["next_cursor"]},
        )
    ).json()
    p3 = (
        await client.get(
            f"/tasks/{task_id}/comments",
            headers={"Authorization": f"Bearer {member_token}"},
            params={"limit": 2, "cursor": p2["next_cursor"]},
        )
    ).json()

    assert [c["id"] for c in p1["items"] + p2["items"] + p3["items"]] == created_ids
    assert p3["next_cursor"] is None
