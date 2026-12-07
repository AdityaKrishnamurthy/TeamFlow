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


async def test_membership_management_and_single_owner_invariant(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    owner, owner_token = await _create_user_with_token(
        db_session, test_settings, email="mem-owner@example.com", name="Owner"
    )
    admin, admin_token = await _create_user_with_token(
        db_session, test_settings, email="mem-admin@example.com", name="Admin"
    )
    member, member_token = await _create_user_with_token(
        db_session, test_settings, email="mem-member@example.com", name="Member"
    )
    viewer, _ = await _create_user_with_token(
        db_session, test_settings, email="mem-viewer@example.com", name="Viewer"
    )
    outsider, _ = await _create_user_with_token(
        db_session, test_settings, email="mem-out@example.com", name="Outsider"
    )

    proj_resp = await client.post(
        "/projects",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"name": "RBAC Team"},
    )
    project_id = proj_resp.json()["id"]

    db_session.add_all(
        [
            ProjectMember(project_id=project_id, user_id=admin.id, role=ProjectRole.ADMIN),
            ProjectMember(project_id=project_id, user_id=member.id, role=ProjectRole.MEMBER),
            ProjectMember(project_id=project_id, user_id=viewer.id, role=ProjectRole.VIEWER),
        ]
    )
    await db_session.commit()

    members_resp = await client.get(
        f"/projects/{project_id}/members",
        headers={"Authorization": f"Bearer {member_token}"},
    )
    assert members_resp.status_code == 200
    assert [m["role"] for m in members_resp.json()] == ["owner", "admin", "member", "viewer"]

    # Admin cannot change owner or promote member to owner/admin.
    assert (
        await client.patch(
            f"/projects/{project_id}/members/{owner.id}",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"role": "viewer"},
        )
    ).status_code == 403
    assert (
        await client.patch(
            f"/projects/{project_id}/members/{member.id}",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"role": "owner"},
        )
    ).status_code == 403
    assert (
        await client.patch(
            f"/projects/{project_id}/members/{member.id}",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"role": "admin"},
        )
    ).status_code == 403

    # Admin can demote member -> viewer and remove viewer.
    demote = await client.patch(
        f"/projects/{project_id}/members/{member.id}",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"role": "viewer"},
    )
    assert demote.status_code == 200
    assert demote.json()["role"] == "viewer"

    remove_viewer = await client.delete(
        f"/projects/{project_id}/members/{viewer.id}",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert remove_viewer.status_code == 204

    # Owner cannot leave before transferring ownership.
    owner_leave = await client.post(
        f"/projects/{project_id}/leave",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert owner_leave.status_code == 409

    # Non-owner cannot transfer ownership; transfer to non-member fails with 422.
    assert (
        await client.post(
            f"/projects/{project_id}/transfer-ownership",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"new_owner_id": str(admin.id)},
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/projects/{project_id}/transfer-ownership",
            headers={"Authorization": f"Bearer {owner_token}"},
            json={"new_owner_id": str(outsider.id)},
        )
    ).status_code == 422

    # Transfer ownership to admin; single-owner invariant holds.
    transfer = await client.post(
        f"/projects/{project_id}/transfer-ownership",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"new_owner_id": str(admin.id)},
    )
    assert transfer.status_code == 200
    assert transfer.json()["owner_id"] == str(admin.id)
    assert transfer.json()["role"] == "admin"

    owners = (
        (
            await db_session.execute(
                select(ProjectMember).where(
                    ProjectMember.project_id == project_id,
                    ProjectMember.role == ProjectRole.OWNER,
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(owners) == 1
    assert owners[0].user_id == admin.id

    # Former owner is now admin and can leave.
    assert (
        await client.post(
            f"/projects/{project_id}/leave",
            headers={"Authorization": f"Bearer {owner_token}"},
        )
    ).status_code == 204
    assert (
        await client.get(
            f"/projects/{project_id}",
            headers={"Authorization": f"Bearer {owner_token}"},
        )
    ).status_code == 404
