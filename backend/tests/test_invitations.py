from app.auth.passwords import hash_password
from app.auth.tokens import create_access_token
from app.core.config import Settings
from app.models.enums import ProjectRole
from app.models.invitation import Invitation
from app.models.project import ProjectMember
from app.models.user import User
from app.services.invitations import hash_invitation_token
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def _make_user(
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


async def test_create_list_and_revoke_invitation_stores_only_token_hash(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    owner, owner_token = await _make_user(
        db_session, test_settings, email="inv-owner@example.com", name="Owner"
    )
    admin, admin_token = await _make_user(
        db_session, test_settings, email="inv-admin@example.com", name="Admin"
    )
    member, member_token = await _make_user(
        db_session, test_settings, email="inv-member@example.com", name="Member"
    )
    outsider, outsider_token = await _make_user(
        db_session, test_settings, email="inv-outsider@example.com", name="Outsider"
    )

    project_resp = await client.post(
        "/projects",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"name": "Invite Workspace"},
    )
    project_id = project_resp.json()["id"]

    db_session.add_all(
        [
            ProjectMember(project_id=project_id, user_id=admin.id, role=ProjectRole.ADMIN),
            ProjectMember(project_id=project_id, user_id=member.id, role=ProjectRole.MEMBER),
        ]
    )
    await db_session.commit()

    # Role and permission boundaries.
    assert (
        await client.post(
            f"/projects/{project_id}/invitations",
            headers={"Authorization": f"Bearer {member_token}"},
            json={"email": "abhiram@example.com", "role": "member"},
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/projects/{project_id}/invitations",
            headers={"Authorization": f"Bearer {outsider_token}"},
            json={"email": "abhiram@example.com", "role": "member"},
        )
    ).status_code == 404
    assert (
        await client.post(
            f"/projects/{project_id}/invitations",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"email": "abhiram@example.com", "role": "owner"},
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/projects/{project_id}/invitations",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"email": member.email, "role": "viewer"},
        )
    ).status_code == 409

    # Valid invite created by admin for member role.
    create_resp = await client.post(
        f"/projects/{project_id}/invitations",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"email": "Abhiram@Example.com", "role": "member"},
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["email"] == "abhiram@example.com"
    assert created["accept_url"].startswith("http://localhost:3000/invite/")
    raw_token = created["accept_url"].rsplit("/", 1)[-1]

    stored = (
        await db_session.execute(select(Invitation).where(Invitation.id == created["id"]))
    ).scalar_one()
    assert stored.token_hash != raw_token
    assert stored.token_hash == hash_invitation_token(raw_token)

    # Re-inviting the same pending email fails with 409.
    dup = await client.post(
        f"/projects/{project_id}/invitations",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"email": "abhiram@example.com", "role": "viewer"},
    )
    assert dup.status_code == 409

    # Listing pending invites returns the invite.
    listed = await client.get(
        f"/projects/{project_id}/invitations",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert listed.status_code == 200
    assert [i["id"] for i in listed.json()] == [created["id"]]

    # Revoking deletes the pending invite so the email can be re-invited cleanly.
    revoked = await client.delete(
        f"/projects/{project_id}/invitations/{created['id']}",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert revoked.status_code == 204
    listed_after = await client.get(
        f"/projects/{project_id}/invitations",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert listed_after.json() == []

    reinvited = await client.post(
        f"/projects/{project_id}/invitations",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"email": "abhiram@example.com", "role": "admin"},
    )
    assert reinvited.status_code == 201
