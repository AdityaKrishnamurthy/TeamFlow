from app.core.config import Settings
from app.models.outbox import OutboxEvent
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_tasks import _setup_project_users


async def test_outbox_events_emitted_in_same_transaction_and_absent_on_rollback(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    project_id, users = await _setup_project_users(
        client, db_session, test_settings, prefix="outbox1"
    )
    owner_token = users["owner"][1]
    member_user, member_token = users["member"]
    outsider_user = users["outsider"][0]
    member_id = str(member_user.id)
    outsider_id = str(outsider_user.id)

    # 1. Invitation emits invitation.created
    inv_resp = await client.post(
        f"/projects/{project_id}/invitations",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"email": "new-outbox@example.com", "role": "member"},
    )
    assert inv_resp.status_code == 201

    # 2. Task creation with assignee emits task.assigned + board.changed(task.created)
    task_resp = await client.post(
        f"/projects/{project_id}/tasks",
        headers={"Authorization": f"Bearer {member_token}"},
        json={"title": "Wire outbox", "assignee_id": member_id},
    )
    assert task_resp.status_code == 201
    task_id = task_resp.json()["id"]

    # 3. Comment creation emits comment.created + board.changed(comment.created)
    cmt_resp = await client.post(
        f"/tasks/{task_id}/comments",
        headers={"Authorization": f"Bearer {member_token}"},
        json={"body": "Outbox comment"},
    )
    assert cmt_resp.status_code == 201

    events = (
        (
            await db_session.execute(
                select(OutboxEvent).order_by(OutboxEvent.created_at.asc(), OutboxEvent.id.asc())
            )
        )
        .scalars()
        .all()
    )
    event_types = [e.event_type for e in events]
    assert "invitation.created" in event_types
    assert "task.assigned" in event_types
    assert "comment.created" in event_types
    assert any(
        e.event_type == "board.changed" and e.payload["type"] == "task.created" for e in events
    )
    assert any(
        e.event_type == "board.changed" and e.payload["type"] == "comment.created" for e in events
    )

    count_before = (
        await db_session.execute(select(func.count()).select_from(OutboxEvent))
    ).scalar_one()

    # Failed 422 assignee update and 409 version conflict must leave zero new outbox rows.
    assert (
        await client.patch(
            f"/projects/{project_id}/tasks/{task_id}",
            headers={"Authorization": f"Bearer {member_token}", "If-Match": '"1"'},
            json={"assignee_id": outsider_id},
        )
    ).status_code == 422
    assert (
        await client.patch(
            f"/projects/{project_id}/tasks/{task_id}",
            headers={"Authorization": f"Bearer {member_token}", "If-Match": '"99"'},
            json={"title": "Should conflict"},
        )
    ).status_code == 409

    count_after = (
        await db_session.execute(select(func.count()).select_from(OutboxEvent))
    ).scalar_one()
    assert count_after == count_before
