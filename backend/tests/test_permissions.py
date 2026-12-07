from typing import Annotated

import pytest
from app.auth.passwords import hash_password
from app.auth.tokens import create_access_token
from app.core.config import Settings
from app.models.enums import ProjectRole
from app.models.project import Project, ProjectMember
from app.models.user import User
from app.permissions import (
    Action,
    ProjectContext,
    can_assign_role,
    can_leave_project,
    can_manage_role,
    has_permission,
    require,
)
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
    assert can_leave_project(ProjectRole.OWNER) is False
    assert can_leave_project(ProjectRole.ADMIN) is True


# Generated directly from the role matrix in PRD.md.
PRD_MATRIX: dict[tuple[ProjectRole, Action], bool] = {
    (ProjectRole.OWNER, Action.PROJECT_VIEW): True,
    (ProjectRole.ADMIN, Action.PROJECT_VIEW): True,
    (ProjectRole.MEMBER, Action.PROJECT_VIEW): True,
    (ProjectRole.VIEWER, Action.PROJECT_VIEW): True,
    (ProjectRole.OWNER, Action.TASK_CREATE): True,
    (ProjectRole.ADMIN, Action.TASK_CREATE): True,
    (ProjectRole.MEMBER, Action.TASK_CREATE): True,
    (ProjectRole.VIEWER, Action.TASK_CREATE): False,
    (ProjectRole.OWNER, Action.TASK_EDIT): True,
    (ProjectRole.ADMIN, Action.TASK_EDIT): True,
    (ProjectRole.MEMBER, Action.TASK_EDIT): True,
    (ProjectRole.VIEWER, Action.TASK_EDIT): False,
    (ProjectRole.OWNER, Action.TASK_MOVE): True,
    (ProjectRole.ADMIN, Action.TASK_MOVE): True,
    (ProjectRole.MEMBER, Action.TASK_MOVE): True,
    (ProjectRole.VIEWER, Action.TASK_MOVE): False,
    (ProjectRole.OWNER, Action.COMMENT_CREATE): True,
    (ProjectRole.ADMIN, Action.COMMENT_CREATE): True,
    (ProjectRole.MEMBER, Action.COMMENT_CREATE): True,
    (ProjectRole.VIEWER, Action.COMMENT_CREATE): False,
    (ProjectRole.OWNER, Action.COMMENT_EDIT_OWN): True,
    (ProjectRole.ADMIN, Action.COMMENT_EDIT_OWN): True,
    (ProjectRole.MEMBER, Action.COMMENT_EDIT_OWN): True,
    (ProjectRole.VIEWER, Action.COMMENT_EDIT_OWN): False,
    (ProjectRole.OWNER, Action.TASK_DELETE): True,
    (ProjectRole.ADMIN, Action.TASK_DELETE): True,
    (ProjectRole.MEMBER, Action.TASK_DELETE): False,
    (ProjectRole.VIEWER, Action.TASK_DELETE): False,
    (ProjectRole.OWNER, Action.COMMENT_DELETE_ANY): True,
    (ProjectRole.ADMIN, Action.COMMENT_DELETE_ANY): True,
    (ProjectRole.MEMBER, Action.COMMENT_DELETE_ANY): False,
    (ProjectRole.VIEWER, Action.COMMENT_DELETE_ANY): False,
    (ProjectRole.OWNER, Action.COMMENT_DELETE_OWN): True,
    (ProjectRole.ADMIN, Action.COMMENT_DELETE_OWN): True,
    (ProjectRole.MEMBER, Action.COMMENT_DELETE_OWN): True,
    (ProjectRole.VIEWER, Action.COMMENT_DELETE_OWN): False,
    (ProjectRole.OWNER, Action.MEMBER_INVITE): True,
    (ProjectRole.ADMIN, Action.MEMBER_INVITE): True,
    (ProjectRole.MEMBER, Action.MEMBER_INVITE): False,
    (ProjectRole.VIEWER, Action.MEMBER_INVITE): False,
    (ProjectRole.OWNER, Action.MEMBER_MANAGE): True,
    (ProjectRole.ADMIN, Action.MEMBER_MANAGE): True,
    (ProjectRole.MEMBER, Action.MEMBER_MANAGE): False,
    (ProjectRole.VIEWER, Action.MEMBER_MANAGE): False,
    (ProjectRole.OWNER, Action.PROJECT_UPDATE): True,
    (ProjectRole.ADMIN, Action.PROJECT_UPDATE): False,
    (ProjectRole.MEMBER, Action.PROJECT_UPDATE): False,
    (ProjectRole.VIEWER, Action.PROJECT_UPDATE): False,
    (ProjectRole.OWNER, Action.PROJECT_DELETE): True,
    (ProjectRole.ADMIN, Action.PROJECT_DELETE): False,
    (ProjectRole.MEMBER, Action.PROJECT_DELETE): False,
    (ProjectRole.VIEWER, Action.PROJECT_DELETE): False,
    (ProjectRole.OWNER, Action.PROJECT_TRANSFER_OWNERSHIP): True,
    (ProjectRole.ADMIN, Action.PROJECT_TRANSFER_OWNERSHIP): False,
    (ProjectRole.MEMBER, Action.PROJECT_TRANSFER_OWNERSHIP): False,
    (ProjectRole.VIEWER, Action.PROJECT_TRANSFER_OWNERSHIP): False,
}


def test_prd_matrix_covers_every_role_and_action() -> None:
    expected_keys = {(role, action) for role in ProjectRole for action in Action}
    assert set(PRD_MATRIX.keys()) == expected_keys


@pytest.mark.parametrize(
    ("role", "action", "allowed"),
    [(role, action, allowed) for (role, action), allowed in PRD_MATRIX.items()],
)
async def test_permission_matrix_enforced_by_require_dependency(
    role: ProjectRole,
    action: Action,
    allowed: bool,
    test_app: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    route_path = f"/_matrix/projects/{{project_id}}/{action.name.lower()}"

    @test_app.get(route_path)
    async def probe(
        ctx: Annotated[ProjectContext, Depends(require(action))],
    ) -> dict[str, str]:
        return {"role": ctx.membership.role.value}

    owner = User(
        email=f"m-owner-{role.value}-{action.name}@example.com",
        name="Owner",
        password_hash="hash",
    )
    actor = User(
        email=f"m-actor-{role.value}-{action.name}@example.com",
        name="Actor",
        password_hash="hash",
    )
    db_session.add_all([owner, actor])
    await db_session.flush()

    project = Project(name="Matrix Project", owner_id=owner.id)
    db_session.add(project)
    await db_session.flush()

    if role == ProjectRole.OWNER:
        target_user = owner
    else:
        db_session.add(
            ProjectMember(project_id=project.id, user_id=owner.id, role=ProjectRole.OWNER)
        )
        db_session.add(ProjectMember(project_id=project.id, user_id=actor.id, role=role))
        target_user = actor
    if role == ProjectRole.OWNER:
        db_session.add(
            ProjectMember(project_id=project.id, user_id=owner.id, role=ProjectRole.OWNER)
        )
    await db_session.commit()

    token, _ = create_access_token(target_user.id, test_settings)
    resp = await client.get(
        f"/_matrix/projects/{project.id}/{action.name.lower()}",
        headers={"Authorization": f"Bearer {token}"},
    )
    expected_status = 200 if allowed else 403
    assert resp.status_code == expected_status
    assert has_permission(role, action) is allowed
