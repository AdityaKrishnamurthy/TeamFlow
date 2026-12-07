import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.passwords import DUMMY_PASSWORD_HASH, hash_password_async, verify_password_async
from app.auth.tokens import (
    create_access_token,
    generate_refresh_token,
    hash_refresh_token,
)
from app.core.config import Settings
from app.core.errors import ProblemDetailError
from app.models.user import RefreshToken, User


def normalize_email(email: str) -> str:
    """Normalize an email address for case-insensitive comparison and storage."""
    return email.strip().lower()


async def register_user(
    db: AsyncSession,
    *,
    name: str,
    email: str,
    password: str,
) -> User:
    """Create a new user with an Argon2id password hash."""
    normalized = normalize_email(email)
    password_hash = await hash_password_async(password)
    user = User(name=name.strip(), email=normalized, password_hash=password_hash)

    try:
        async with db.begin_nested():
            db.add(user)
            await db.flush()
    except IntegrityError as exc:
        raise ProblemDetailError(
            status_code=409,
            title="Email already registered",
            detail="An account with this email address already exists.",
            error_type="https://teamflow.dev/problems/email-exists",
        ) from exc

    await db.commit()
    await db.refresh(user)
    return user


async def authenticate_user(
    db: AsyncSession,
    *,
    email: str,
    password: str,
) -> User:
    """Verify email and password without leaking whether the email exists."""
    normalized = normalize_email(email)
    user = (
        await db.execute(select(User).where(func.lower(User.email) == normalized))
    ).scalar_one_or_none()

    candidate_hash = user.password_hash if user is not None else DUMMY_PASSWORD_HASH
    password_ok = await verify_password_async(password, candidate_hash)

    if user is None or not password_ok:
        raise ProblemDetailError(
            status_code=401,
            title="Invalid credentials",
            detail="Invalid email or password.",
            error_type="https://teamflow.dev/problems/invalid-credentials",
        )
    return user


async def issue_token_pair(
    db: AsyncSession,
    *,
    user: User,
    settings: Settings,
    family_id: uuid.UUID | None = None,
) -> tuple[str, int, str, RefreshToken]:
    """Create a short-lived access JWT and persist a hashed refresh token."""
    access_token, expires_in = create_access_token(user.id, settings)
    raw_refresh = generate_refresh_token()
    refresh_row = RefreshToken(
        user_id=user.id,
        token_hash=hash_refresh_token(raw_refresh),
        family_id=family_id or uuid.uuid4(),
        expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days),
    )
    db.add(refresh_row)
    await db.flush()
    return access_token, expires_in, raw_refresh, refresh_row


async def rotate_refresh_token(
    db: AsyncSession,
    *,
    raw_token: str | None,
    settings: Settings,
) -> tuple[User, str, int, str]:
    """Rotate a valid refresh token or revoke its entire family on reuse."""
    if not raw_token:
        raise ProblemDetailError(
            status_code=401,
            title="Invalid refresh token",
            detail="Missing refresh token.",
            error_type="https://teamflow.dev/problems/invalid-refresh-token",
        )

    token_hash = hash_refresh_token(raw_token)
    token_row = (
        await db.execute(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
        )
    ).scalar_one_or_none()

    if token_row is None:
        raise ProblemDetailError(
            status_code=401,
            title="Invalid refresh token",
            detail="Refresh token is invalid.",
            error_type="https://teamflow.dev/problems/invalid-refresh-token",
        )

    now = datetime.now(UTC)
    if token_row.revoked_at is not None or token_row.replaced_by is not None:
        await db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.family_id == token_row.family_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        await db.commit()
        raise ProblemDetailError(
            status_code=401,
            title="Refresh token reuse detected",
            detail="Refresh token was already used; session family has been revoked.",
            error_type="https://teamflow.dev/problems/refresh-token-reused",
        )

    if token_row.expires_at <= now:
        raise ProblemDetailError(
            status_code=401,
            title="Refresh token expired",
            detail="Refresh token has expired.",
            error_type="https://teamflow.dev/problems/refresh-token-expired",
        )

    user = (await db.execute(select(User).where(User.id == token_row.user_id))).scalar_one_or_none()
    if user is None:
        raise ProblemDetailError(
            status_code=401,
            title="Invalid refresh token",
            detail="Refresh token is invalid.",
            error_type="https://teamflow.dev/problems/invalid-refresh-token",
        )

    access_token, expires_in, new_raw_refresh, new_row = await issue_token_pair(
        db,
        user=user,
        settings=settings,
        family_id=token_row.family_id,
    )
    token_row.replaced_by = new_row.id
    await db.commit()
    return user, access_token, expires_in, new_raw_refresh


async def logout_family(db: AsyncSession, *, raw_token: str | None) -> None:
    """Revoke the refresh token family associated with the given cookie."""
    if not raw_token:
        return

    token_hash = hash_refresh_token(raw_token)
    family_id = (
        await db.execute(
            select(RefreshToken.family_id).where(RefreshToken.token_hash == token_hash)
        )
    ).scalar_one_or_none()
    if family_id is None:
        return

    now = datetime.now(UTC)
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await db.commit()


async def update_user_profile(db: AsyncSession, *, user: User, name: str) -> User:
    """Update the authenticated user's display name."""
    user.name = name.strip()
    await db.commit()
    await db.refresh(user)
    return user


async def change_user_password(
    db: AsyncSession,
    *,
    user: User,
    current_password: str,
    new_password: str,
) -> None:
    """Verify current password, store new Argon2id hash, and revoke all refresh tokens."""
    if not await verify_password_async(current_password, user.password_hash):
        raise ProblemDetailError(
            status_code=400,
            title="Invalid current password",
            detail="Current password is incorrect.",
            error_type="https://teamflow.dev/problems/invalid-current-password",
        )

    user.password_hash = await hash_password_async(new_password)
    now = datetime.now(UTC)
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await db.commit()
