from app.auth.passwords import hash_password
from app.auth.tokens import create_access_token
from app.core.config import Settings
from app.models.activity import ActivityLog
from app.models.enums import ProjectRole
from app.models.project import ProjectMember
from app.models.user import User
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def _create_user_with_token(
    db_session: AsyncSession,
    settings: Settings,
    *,
    email: str,
    name: str,
) -> tuple[User, str]:
    user = User(email=email, name=name, password_hash=hash_password("strong-password-123"))
    db_session.add(user)
    await db_session.commit()
    token, _ = create_access_token(user.id, settings)
    return user, token


async def test_project_crud_and_non_member_404(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    owner, owner_token = await _create_user_with_token(
        db_session, test_settings, email="proj-owner@example.com", name="Owner"
    )
    outsider, outsider_token = await _create_user_with_token(
        db_session, test_settings, email="proj-outsider@example.com", name="Outsider"
    )
    admin, admin_token = await _create_user_with_token(
        db_session, test_settings, email="proj-admin@example.com", name="Admin"
    )

    create_resp = await client.post(
        "/projects",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"name": "Study Assistant", "description": "Initial scope"},
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    project_id = created["id"]
    assert created["role"] == "owner"
    assert created["owner_id"] == str(owner.id)

    # Add admin member so we can test 403 vs 404 on PATCH/DELETE.
    db_session.add(
        ProjectMember(
            project_id=created["id"],
            user_id=admin.id,
            role=ProjectRole.ADMIN,
        )
    )
    await db_session.commit()

    owner_list = await client.get("/projects", headers={"Authorization": f"Bearer {owner_token}"})
    assert owner_list.status_code == 200
    assert [p["id"] for p in owner_list.json()] == [project_id]

    outsider_list = await client.get(
        "/projects", headers={"Authorization": f"Bearer {outsider_token}"}
    )
    assert outsider_list.status_code == 200
    assert outsider_list.json() == []

    # Non-member receives 404 on every route.
    assert (
        await client.get(
            f"/projects/{project_id}",
            headers={"Authorization": f"Bearer {outsider_token}"},
        )
    ).status_code == 404
    assert (
        await client.patch(
            f"/projects/{project_id}",
            headers={"Authorization": f"Bearer {outsider_token}"},
            json={"name": "Hacked"},
        )
    ).status_code == 404
    assert (
        await client.delete(
            f"/projects/{project_id}",
            headers={"Authorization": f"Bearer {outsider_token}"},
        )
    ).status_code == 404

    # Admin member gets 200 on GET, 403 on PATCH/DELETE.
    assert (
        await client.get(
            f"/projects/{project_id}",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/projects/{project_id}",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"name": "Admin Rename"},
        )
    ).status_code == 403
    assert (
        await client.delete(
            f"/projects/{project_id}",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
    ).status_code == 403

    # Owner rename succeeds and records an activity log row.
    patch_resp = await client.patch(
        f"/projects/{project_id}",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"name": "Study Assistant v2"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["name"] == "Study Assistant v2"

    logs = (
        (
            await db_session.execute(
                select(ActivityLog)
                .where(ActivityLog.project_id == project_id)
                .order_by(ActivityLog.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    assert [log.action for log in logs] == ["project.created", "project.updated"]
    assert logs[1].meta == {"name": ["Study Assistant", "Study Assistant v2"]}

    del_resp = await client.delete(
        f"/projects/{project_id}",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert del_resp.status_code == 204
    assert (
        await client.get(
            f"/projects/{project_id}",
            headers={"Authorization": f"Bearer {owner_token}"},
        )
    ).status_code == 404
