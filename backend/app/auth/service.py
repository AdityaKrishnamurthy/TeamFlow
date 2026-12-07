import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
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
