from app.auth.passwords import hash_password
from app.auth.tokens import create_access_token
from app.core.config import Settings
from app.models.enums import ProjectRole
from app.models.project import ProjectMember
from app.models.user import User
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession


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
    assert [t["id"] for t in listed.json()] == [task_id]

    fetched = await client.get(
        f"/projects/{project_id}/tasks/{task_id}",
        headers={"Authorization": f"Bearer {viewer_token}"},
    )
    assert fetched.status_code == 200
    assert fetched.json()["title"] == "Design schema"

    # Updating to non-member assignee fails with 422.
    bad_patch = await client.patch(
        f"/projects/{project_id}/tasks/{task_id}",
        headers={"Authorization": f"Bearer {member_token}"},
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
