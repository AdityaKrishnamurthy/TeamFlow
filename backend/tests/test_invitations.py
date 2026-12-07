import asyncio
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta

from app.auth.passwords import hash_password
from app.auth.tokens import create_access_token
from app.core.config import Settings
from app.db.redis import get_redis
from app.db.session import create_session_factory, get_db
from app.main import create_app
from app.models.enums import ProjectRole
from app.models.invitation import Invitation
from app.models.outbox import OutboxEvent
from app.models.project import Project, ProjectMember
from app.models.user import User
from app.services.invitations import create_invitation, hash_invitation_token
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession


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


async def test_preview_and_accept_invitation_flow(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    _, owner_token = await _make_user(
        db_session, test_settings, email="prev-owner@example.com", name="Aditya"
    )
    _, wrong_token = await _make_user(
        db_session, test_settings, email="wrong@example.com", name="Wrong User"
    )
    invitee, invitee_token = await _make_user(
        db_session, test_settings, email="abhiram2@example.com", name="Abhiram"
    )

    project_resp = await client.post(
        "/projects",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"name": "Study Assistant"},
    )
    project_id = project_resp.json()["id"]

    inv_resp = await client.post(
        f"/projects/{project_id}/invitations",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"email": "Abhiram2@Example.com", "role": "member"},
    )
    raw_token = inv_resp.json()["accept_url"].rsplit("/", 1)[-1]

    # Public preview works without auth.
    preview = await client.get(f"/invitations/{raw_token}")
    assert preview.status_code == 200
    preview_data = preview.json()
    assert preview_data["project_name"] == "Study Assistant"
    assert preview_data["inviter_name"] == "Aditya"
    assert preview_data["role"] == "member"

    # Unauthenticated accept -> 401; wrong email -> 403.
    assert (await client.post(f"/invitations/{raw_token}/accept")).status_code == 401
    assert (
        await client.post(
            f"/invitations/{raw_token}/accept",
            headers={"Authorization": f"Bearer {wrong_token}"},
        )
    ).status_code == 403

    # Matching user accepts -> 200 and becomes a member.
    accept = await client.post(
        f"/invitations/{raw_token}/accept",
        headers={"Authorization": f"Bearer {invitee_token}"},
    )
    assert accept.status_code == 200
    assert accept.json()["id"] == project_id
    assert accept.json()["role"] == "member"

    member_row = (
        await db_session.execute(
            select(ProjectMember).where(
                ProjectMember.project_id == project_id,
                ProjectMember.user_id == invitee.id,
            )
        )
    ).scalar_one()
    assert member_row.role == ProjectRole.MEMBER

    # Previewing or accepting a second time returns 409.
    assert (await client.get(f"/invitations/{raw_token}")).status_code == 409
    assert (
        await client.post(
            f"/invitations/{raw_token}/accept",
            headers={"Authorization": f"Bearer {invitee_token}"},
        )
    ).status_code == 409


async def test_expired_and_unknown_invitations_return_410_and_404(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    _, owner_token = await _make_user(
        db_session, test_settings, email="exp-owner@example.com", name="Owner"
    )
    _, invitee_token = await _make_user(
        db_session, test_settings, email="exp-invitee@example.com", name="Invitee"
    )
    project_id = (
        await client.post(
            "/projects",
            headers={"Authorization": f"Bearer {owner_token}"},
            json={"name": "Expiry Project"},
        )
    ).json()["id"]

    inv_resp = await client.post(
        f"/projects/{project_id}/invitations",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"email": "exp-invitee@example.com", "role": "member"},
    )
    inv_id = inv_resp.json()["id"]
    raw_token = inv_resp.json()["accept_url"].rsplit("/", 1)[-1]

    inv_row = (
        await db_session.execute(select(Invitation).where(Invitation.id == inv_id))
    ).scalar_one()
    inv_row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db_session.commit()

    preview_exp = await client.get(f"/invitations/{raw_token}")
    assert preview_exp.status_code == 410
    accept_exp = await client.post(
        f"/invitations/{raw_token}/accept",
        headers={"Authorization": f"Bearer {invitee_token}"},
    )
    assert accept_exp.status_code == 410

    assert (await client.get("/invitations/does-not-exist-token")).status_code == 404


async def test_concurrent_invitation_acceptance_creates_single_membership(
    db_engine: AsyncEngine,
    redis_client: Redis,
    test_settings: Settings,
) -> None:
    session_factory = create_session_factory(db_engine)
    owner_id = None
    invitee_id = None
    project_id = None

    try:
        async with session_factory() as setup_db:
            owner = User(
                email="conc-owner@example.com",
                name="Conc Owner",
                password_hash=hash_password("strong-password-123"),
            )
            invitee = User(
                email="conc-invitee@example.com",
                name="Conc Invitee",
                password_hash=hash_password("strong-password-123"),
            )
            setup_db.add_all([owner, invitee])
            await setup_db.flush()
            owner_id = owner.id
            invitee_id = invitee.id

            project = Project(name="Concurrency Project", owner_id=owner.id)
            setup_db.add(project)
            await setup_db.flush()
            project_id = project.id

            owner_member = ProjectMember(
                project_id=project.id, user_id=owner.id, role=ProjectRole.OWNER
            )
            setup_db.add(owner_member)
            await setup_db.flush()

            created = await create_invitation(
                setup_db,
                project=project,
                inviter_membership=owner_member,
                email=invitee.email,
                role=ProjectRole.MEMBER,
                settings=test_settings,
            )
            assert created.accept_url is not None
            raw_token = created.accept_url.rsplit("/", 1)[-1]

        app = create_app(test_settings)
        app.state.redis = redis_client

        async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
            async with session_factory() as req_session:
                yield req_session

        async def override_get_redis() -> Redis:
            return redis_client

        app.dependency_overrides[get_db] = override_get_db
        app.dependency_overrides[get_redis] = override_get_redis

        invitee_token, _ = create_access_token(invitee_id, test_settings)

        async def send_accept() -> int:
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url="https://test",
            ) as req_client:
                resp = await req_client.post(
                    f"/invitations/{raw_token}/accept",
                    headers={"Authorization": f"Bearer {invitee_token}"},
                )
                return resp.status_code

        statuses = await asyncio.gather(send_accept(), send_accept())
        assert sorted(statuses) == [200, 409]

        async with session_factory() as verify_db:
            memberships = (
                (
                    await verify_db.execute(
                        select(ProjectMember).where(
                            ProjectMember.project_id == project_id,
                            ProjectMember.user_id == invitee_id,
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(memberships) == 1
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
            if invitee_id is not None:
                await cleanup_db.execute(delete(User).where(User.id == invitee_id))
            await cleanup_db.commit()
