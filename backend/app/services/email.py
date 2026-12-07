import asyncio
import html
import logging
import smtplib
from email.message import EmailMessage

from app.core.config import Settings

logger = logging.getLogger(__name__)


def render_invitation_email(
    *,
    project_name: str,
    inviter_name: str,
    role: str,
    accept_url: str,
) -> tuple[str, str, str]:
    """Render subject, plain-text, and HTML body for a project invitation email."""
    subject = f"You're invited to join {project_name} on TeamFlow"
    text_body = (
        f"{inviter_name} invited you to join '{project_name}' as a {role}.\n\n"
        f"Accept your invitation: {accept_url}\n"
        "This link expires in 7 days and can only be used once."
    )
    esc_project = html.escape(project_name)
    esc_inviter = html.escape(inviter_name)
    esc_role = html.escape(role)
    esc_url = html.escape(accept_url, quote=True)
    html_body = (
        '<!doctype html><html><body style="font-family:sans-serif;line-height:1.5;color:#111;">'
        f"<h2>Join {esc_project} on TeamFlow</h2>"
        f"<p><strong>{esc_inviter}</strong> invited you as <strong>{esc_role}</strong>.</p>"
        f'<p><a href="{esc_url}" style="display:inline-block;padding:10px 18px;'
        'background:#111;color:#fff;text-decoration:none;border-radius:6px;">'
        "Accept invitation</a></p>"
        f'<p style="color:#555;font-size:13px;">Or open: {esc_url}</p>'
        "</body></html>"
    )
    return subject, text_body, html_body


def render_task_assigned_email(
    *,
    project_name: str,
    title: str,
    assignee_name: str,
    task_url: str,
) -> tuple[str, str, str]:
    """Render subject, plain-text, and HTML body for a task assignment email."""
    subject = f"[{project_name}] Task assigned: {title}"
    text_body = (
        f"Hi {assignee_name},\n\n"
        f"You were assigned to '{title}' in '{project_name}'.\n"
        f"Open task: {task_url}\n"
    )
    esc_project = html.escape(project_name)
    esc_title = html.escape(title)
    esc_name = html.escape(assignee_name)
    esc_url = html.escape(task_url, quote=True)
    html_body = (
        '<!doctype html><html><body style="font-family:sans-serif;line-height:1.5;color:#111;">'
        f"<p>Hi {esc_name},</p>"
        f"<p>You were assigned to <strong>{esc_title}</strong> in "
        f"<strong>{esc_project}</strong>.</p>"
        f'<p><a href="{esc_url}" style="display:inline-block;padding:10px 18px;'
        'background:#111;color:#fff;text-decoration:none;border-radius:6px;">'
        "View task</a></p>"
        "</body></html>"
    )
    return subject, text_body, html_body


def _send_smtp_sync(
    *,
    host: str,
    port: int,
    sender: str,
    recipient: str,
    subject: str,
    text_body: str,
    html_body: str,
) -> None:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    with smtplib.SMTP(host, port, timeout=10) as smtp:
        smtp.send_message(msg)


async def send_email(
    settings: Settings,
    *,
    recipient: str,
    subject: str,
    text_body: str,
    html_body: str,
) -> None:
    """Send an email via SMTP (offloaded to a thread) or log if SMTP is unconfigured."""
    if not settings.smtp_host:
        logger.info("SMTP disabled; skipping email delivery", extra={"subject": subject})
        return

    await asyncio.to_thread(
        _send_smtp_sync,
        host=settings.smtp_host,
        port=settings.smtp_port,
        sender=settings.smtp_from,
        recipient=recipient,
        subject=subject,
        text_body=text_body,
        html_body=html_body,
    )
