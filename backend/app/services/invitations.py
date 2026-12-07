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
from app.outbox import emit
from app.permissions import can_assign_role
from app.schemas.invitations import InvitationPreviewResponse, InvitationResponse
from app.schemas.projects import ProjectResponse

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

    inviter_name = (
        await db.execute(select(User.name).where(User.id == inviter_membership.user_id))
    ).scalar_one_or_none()
    base = settings.frontend_url.rstrip("/")
    full_accept_url = f"{base}/invite/{raw_token}"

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
    emit(
        db,
        "invitation.created",
        {
            "invitation_id": str(invitation.id),
            "project_id": str(project.id),
            "project_name": project.name,
            "email": normalized_email,
            "role": role.value,
            "inviter_name": inviter_name or "A teammate",
            "accept_url": full_accept_url,
        },
    )
    await db.commit()
    await db.refresh(invitation)

    accept_url: str | None = full_accept_url if settings.environment == "development" else None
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


async def preview_invitation(
    db: AsyncSession,
    *,
    raw_token: str,
) -> InvitationPreviewResponse:
    """Return public project and role details for a valid, unaccepted invitation token."""
    token_hash = hash_invitation_token(raw_token)
    row = (
        await db.execute(
            select(Invitation, Project, User.name)
            .join(Project, Project.id == Invitation.project_id)
            .outerjoin(User, User.id == Invitation.invited_by)
            .where(Invitation.token_hash == token_hash)
        )
    ).one_or_none()
    if row is None:
        raise ProblemDetailError(
            status_code=404,
            title="Invitation not found",
            detail="Invitation link is invalid.",
            error_type="https://teamflow.dev/problems/invitation-not-found",
        )

    invitation, project, inviter_name = row
    if invitation.accepted_at is not None:
        raise ProblemDetailError(
            status_code=409,
            title="Invitation already accepted",
            detail="This invitation has already been accepted.",
            error_type="https://teamflow.dev/problems/invitation-accepted",
        )
    if invitation.expires_at <= datetime.now(UTC):
        raise ProblemDetailError(
            status_code=410,
            title="Invitation expired",
            detail="This invitation link has expired.",
            error_type="https://teamflow.dev/problems/invitation-expired",
        )

    return InvitationPreviewResponse(
        project_id=project.id,
        project_name=project.name,
        inviter_name=inviter_name,
        role=invitation.role,
        expires_at=invitation.expires_at,
    )


async def accept_invitation(
    db: AsyncSession,
    *,
    raw_token: str,
    user: User,
) -> ProjectResponse:
    """Atomically accept an invitation, create project membership, and log activity."""
    token_hash = hash_invitation_token(raw_token)
    invitation = (
        await db.execute(
            select(Invitation).where(Invitation.token_hash == token_hash).with_for_update()
        )
    ).scalar_one_or_none()

    if invitation is None:
        raise ProblemDetailError(
            status_code=404,
            title="Invitation not found",
            detail="Invitation link is invalid.",
            error_type="https://teamflow.dev/problems/invitation-not-found",
        )
    if invitation.accepted_at is not None:
        raise ProblemDetailError(
            status_code=409,
            title="Invitation already accepted",
            detail="This invitation has already been accepted.",
            error_type="https://teamflow.dev/problems/invitation-accepted",
        )
    now = datetime.now(UTC)
    if invitation.expires_at <= now:
        raise ProblemDetailError(
            status_code=410,
            title="Invitation expired",
            detail="This invitation link has expired.",
            error_type="https://teamflow.dev/problems/invitation-expired",
        )
    if normalize_email(user.email) != normalize_email(invitation.email):
        raise ProblemDetailError(
            status_code=403,
            title="Email mismatch",
            detail="This invitation was sent to a different email address.",
            error_type="https://teamflow.dev/problems/invitation-email-mismatch",
        )

    project = (
        await db.execute(select(Project).where(Project.id == invitation.project_id))
    ).scalar_one()

    try:
        async with db.begin_nested():
            db.add(
                ProjectMember(
                    project_id=project.id,
                    user_id=user.id,
                    role=invitation.role,
                )
            )
            await db.flush()
    except IntegrityError as exc:
        raise ProblemDetailError(
            status_code=409,
            title="Already a member",
            detail="You are already a member of this project.",
            error_type="https://teamflow.dev/problems/already-member",
        ) from exc

    invitation.accepted_at = now
    db.add(
        ActivityLog(
            project_id=project.id,
            actor_id=user.id,
            entity_type="invitation",
            entity_id=invitation.id,
            action="invitation.accepted",
            meta={"email": user.email, "role": invitation.role.value},
        )
    )
    await db.commit()

    return ProjectResponse(
        id=project.id,
        name=project.name,
        description=project.description,
        owner_id=project.owner_id,
        role=invitation.role,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )
