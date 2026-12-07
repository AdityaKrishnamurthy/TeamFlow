import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from jwt.exceptions import ExpiredSignatureError, InvalidTokenError

from app.core.config import Settings
from app.core.errors import ProblemDetailError


@dataclass(frozen=True, slots=True)
class AccessTokenClaims:
    """Validated claims extracted from a TeamFlow JWT access token."""

    user_id: uuid.UUID
    jti: str
    issued_at: datetime
    expires_at: datetime


def create_access_token(user_id: uuid.UUID, settings: Settings) -> tuple[str, int]:
    """Create a signed HS256 JWT access token and return (token, expires_in_seconds)."""
    now = datetime.now(UTC)
    expires_in = settings.access_token_expire_minutes * 60
    expires_at = now + timedelta(seconds=expires_in)
    payload = {
        "sub": str(user_id),
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": str(uuid.uuid4()),
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm="HS256")
    return token, expires_in


def decode_access_token(token: str, settings: Settings) -> AccessTokenClaims:
    """Decode and validate a JWT access token, raising 401 ProblemDetailError on failure."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=["HS256"],
            options={"require": ["sub", "exp", "iat", "jti"]},
        )
        user_id = uuid.UUID(str(payload["sub"]))
        jti = str(payload["jti"])
        issued_at = datetime.fromtimestamp(int(payload["iat"]), tz=UTC)
        expires_at = datetime.fromtimestamp(int(payload["exp"]), tz=UTC)
    except ExpiredSignatureError as exc:
        raise ProblemDetailError(
            status_code=401,
            title="Token expired",
            detail="Access token has expired.",
            error_type="https://teamflow.dev/problems/token-expired",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except (InvalidTokenError, ValueError, KeyError, TypeError) as exc:
        raise ProblemDetailError(
            status_code=401,
            title="Invalid token",
            detail="Could not validate access token.",
            error_type="https://teamflow.dev/problems/invalid-token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    return AccessTokenClaims(
        user_id=user_id,
        jti=jti,
        issued_at=issued_at,
        expires_at=expires_at,
    )


def generate_refresh_token() -> str:
    """Generate a cryptographically random 256-bit URL-safe refresh token."""
    return secrets.token_urlsafe(32)


def hash_refresh_token(raw_token: str) -> str:
    """Compute the SHA-256 hex digest of a refresh token for database storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
