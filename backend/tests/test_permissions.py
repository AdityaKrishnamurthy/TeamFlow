from typing import Annotated

from app.auth.passwords import hash_password
from app.auth.tokens import create_access_token
from app.core.config import Settings
from app.models.enums import ProjectRole
from app.models.project import Project, ProjectMember
from app.models.user import User
from app.permissions import Action, ProjectContext, can_assign_role, can_manage_role, require
from fastapi import Depends, FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession


async def test_require_dependency_enforces_404_for_non_member_and_403_for_viewer(
    test_app: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    @test_app.get("/_test/projects/{project_id}/edit")
    async def edit_probe(
        ctx: Annotated[ProjectContext, Depends(require(Action.TASK_EDIT))],
    ) -> dict[str, str]:
        return {"project_id": str(ctx.project.id), "role": ctx.membership.role.value}

    owner = User(
        email="perm-owner@example.com", name="Owner", password_hash=hash_password("pass123456")
    )
    viewer = User(
        email="perm-viewer@example.com", name="Viewer", password_hash=hash_password("pass123456")
    )
    outsider = User(
        email="perm-out@example.com", name="Outsider", password_hash=hash_password("pass123456")
    )
    db_session.add_all([owner, viewer, outsider])
    await db_session.flush()

    project = Project(name="RBAC Probe", owner_id=owner.id)
    db_session.add(project)
    await db_session.flush()

    db_session.add_all(
        [
            ProjectMember(project_id=project.id, user_id=owner.id, role=ProjectRole.OWNER),
            ProjectMember(project_id=project.id, user_id=viewer.id, role=ProjectRole.VIEWER),
        ]
    )
    await db_session.commit()

    owner_token, _ = create_access_token(owner.id, test_settings)
    viewer_token, _ = create_access_token(viewer.id, test_settings)
    outsider_token, _ = create_access_token(outsider.id, test_settings)

    ok = await client.get(
        f"/_test/projects/{project.id}/edit",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert ok.status_code == 200
    assert ok.json()["role"] == "owner"

    forbidden = await client.get(
        f"/_test/projects/{project.id}/edit",
        headers={"Authorization": f"Bearer {viewer_token}"},
    )
    assert forbidden.status_code == 403
    assert forbidden.headers["content-type"].startswith("application/problem+json")

    hidden = await client.get(
        f"/_test/projects/{project.id}/edit",
        headers={"Authorization": f"Bearer {outsider_token}"},
    )
    assert hidden.status_code == 404
    assert hidden.headers["content-type"].startswith("application/problem+json")


def test_role_hierarchy_helpers() -> None:
    assert can_manage_role(ProjectRole.OWNER, ProjectRole.ADMIN) is True
    assert can_manage_role(ProjectRole.ADMIN, ProjectRole.ADMIN) is False
    assert can_manage_role(ProjectRole.ADMIN, ProjectRole.MEMBER) is True
    assert can_assign_role(ProjectRole.OWNER, ProjectRole.ADMIN) is True
    assert can_assign_role(ProjectRole.OWNER, ProjectRole.OWNER) is False
    assert can_assign_role(ProjectRole.ADMIN, ProjectRole.MEMBER) is True
    assert can_assign_role(ProjectRole.ADMIN, ProjectRole.ADMIN) is False
