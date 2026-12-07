import json
from functools import partial

from redis.asyncio import Redis

from app.core.config import Settings
from app.models.outbox import OutboxEvent
from app.services.email import (
    render_invitation_email,
    render_task_assigned_email,
    send_email,
)
from app.services.outbox_relay import OutboxHandler


async def handle_invitation_created(
    event: OutboxEvent,
    *,
    redis: Redis,
    settings: Settings,
) -> None:
    """Send the single-use invitation link email via SMTP."""
    _ = redis
    payload = event.payload
    subject, text_body, html_body = render_invitation_email(
        project_name=str(payload["project_name"]),
        inviter_name=str(payload.get("inviter_name", "A teammate")),
        role=str(payload["role"]),
        accept_url=str(payload["accept_url"]),
    )
    await send_email(
        settings,
        recipient=str(payload["email"]),
        subject=subject,
        text_body=text_body,
        html_body=html_body,
    )


async def handle_task_assigned(
    event: OutboxEvent,
    *,
    redis: Redis,
    settings: Settings,
) -> None:
    """Send a task assignment notification email via SMTP."""
    _ = redis
    payload = event.payload
    project_id = str(payload["project_id"])
    task_id = str(payload["task_id"])
    task_url = f"{settings.frontend_url.rstrip('/')}/projects/{project_id}/board?task={task_id}"
    subject, text_body, html_body = render_task_assigned_email(
        project_name=str(payload["project_name"]),
        title=str(payload["title"]),
        assignee_name=str(payload.get("assignee_name", "there")),
        task_url=task_url,
    )
    await send_email(
        settings,
        recipient=str(payload["assignee_email"]),
        subject=subject,
        text_body=text_body,
        html_body=html_body,
    )


async def handle_board_changed(event: OutboxEvent, *, redis: Redis) -> None:
    """Publish committed board mutations to Redis channel project:{id}."""
    payload = event.payload
    project_id = str(payload["project_id"])
    message = json.dumps(
        {
            "type": payload["type"],
            "data": payload["data"],
            "version": payload.get("version"),
            "actor_id": payload.get("actor_id"),
        }
    )
    await redis.publish(f"project:{project_id}", message)


async def handle_comment_created(event: OutboxEvent, *, redis: Redis) -> None:
    """Acknowledge comment.created outbox events (live broadcast goes via board.changed)."""
    _ = event, redis


def build_outbox_handlers(settings: Settings) -> dict[str, OutboxHandler]:
    """Assemble the outbox event handler registry for the arq worker."""
    return {
        "invitation.created": partial(handle_invitation_created, settings=settings),
        "task.assigned": partial(handle_task_assigned, settings=settings),
        "board.changed": handle_board_changed,
        "comment.created": handle_comment_created,
    }
