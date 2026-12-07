import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.service import normalize_email
from app.auth.tokens import hash_refresh_token
from app.core.config import Settings
from app.core.errors import ProblemDetailError
from app.models.activity import ActivityLog
from app.models.enums import ProjectRole
from app.models.invitation import Invitation
from app.models.project import Project, ProjectMember
from app.models.user import User
from app.permissions import can_assign_role
from app.schemas.invitations import InvitationResponse

INVITATION_TTL_DAYS = 7


def hash_invitation_token(raw_token: str) -> str:
    """Hash an invitation token with SHA-256 before database storage or lookup."""
    return hash_refresh_token(raw_token)


def _to_invitation_response(
    invitation: Invitation,
    *,
    accept_url: str | None = None,
) -> InvitationResponse:
    return InvitationResponse(
        id=invitation.id,
        project_id=invitation.project_id,
        email=invitation.email,
        role=invitation.role,
        invited_by=invitation.invited_by,
        expires_at=invitation.expires_at,
        accepted_at=invitation.accepted_at,
        created_at=invitation.created_at,
        accept_url=accept_url,
    )


async def create_invitation(
    db: AsyncSession,
    *,
    project: Project,
    inviter_membership: ProjectMember,
    email: str,
    role: ProjectRole,
    settings: Settings,
) -> InvitationResponse:
    """Create a 7-day expiring single-use project invitation storing only the token hash."""
    if not can_assign_role(inviter_membership.role, role):
        raise ProblemDetailError(
            status_code=403,
            title="Forbidden",
            detail="You cannot invite a member with a role equal to or above your own.",
            error_type="https://teamflow.dev/problems/forbidden",
        )

    normalized_email = normalize_email(email)

    existing_member = (
        await db.execute(
            select(ProjectMember)
            .join(User, User.id == ProjectMember.user_id)
            .where(
                ProjectMember.project_id == project.id,
                func.lower(User.email) == normalized_email,
            )
        )
    ).scalar_one_or_none()
    if existing_member is not None:
        raise ProblemDetailError(
            status_code=409,
            title="Already a member",
            detail="This user is already a member of the project.",
            error_type="https://teamflow.dev/problems/already-member",
        )

    raw_token = secrets.token_urlsafe(32)
    invitation = Invitation(
        project_id=project.id,
        email=normalized_email,
        role=role,
        token_hash=hash_invitation_token(raw_token),
        invited_by=inviter_membership.user_id,
        expires_at=datetime.now(UTC) + timedelta(days=INVITATION_TTL_DAYS),
    )

    try:
        async with db.begin_nested():
            db.add(invitation)
            await db.flush()
    except IntegrityError as exc:
        raise ProblemDetailError(
            status_code=409,
            title="Pending invitation exists",
            detail="A pending invitation already exists for this email in this project.",
            error_type="https://teamflow.dev/problems/invitation-exists",
        ) from exc

    db.add(
        ActivityLog(
            project_id=project.id,
            actor_id=inviter_membership.user_id,
            entity_type="invitation",
            entity_id=invitation.id,
            action="invitation.created",
            meta={"email": normalized_email, "role": role.value},
        )
    )
    await db.commit()
    await db.refresh(invitation)

    accept_url: str | None = None
    if settings.environment == "development":
        base = settings.frontend_url.rstrip("/")
        accept_url = f"{base}/invite/{raw_token}"

    return _to_invitation_response(invitation, accept_url=accept_url)


async def list_pending_invitations(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
) -> list[InvitationResponse]:
    """List pending (unaccepted) invitations for a project, newest first."""
    rows = (
        (
            await db.execute(
                select(Invitation)
                .where(
                    Invitation.project_id == project_id,
                    Invitation.accepted_at.is_(None),
                )
                .order_by(Invitation.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return [_to_invitation_response(inv) for inv in rows]


async def revoke_invitation(
    db: AsyncSession,
    *,
    project: Project,
    actor_id: uuid.UUID,
    invitation_id: uuid.UUID,
) -> None:
    """Delete a pending invitation so it can no longer be accepted."""
    invitation = (
        await db.execute(
            select(Invitation).where(
                Invitation.id == invitation_id,
                Invitation.project_id == project.id,
                Invitation.accepted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if invitation is None:
        raise ProblemDetailError(
            status_code=404,
            title="Invitation not found",
            detail="Pending invitation not found.",
            error_type="https://teamflow.dev/problems/invitation-not-found",
        )

    email = invitation.email
    await db.delete(invitation)
    db.add(
        ActivityLog(
            project_id=project.id,
            actor_id=actor_id,
            entity_type="invitation",
            entity_id=invitation_id,
            action="invitation.revoked",
            meta={"email": email},
        )
    )
    await db.commit()
