from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.tokens import decode_access_token
from app.core.config import Settings
from app.core.errors import ProblemDetailError
from app.db.session import get_db
from app.models.user import User

_bearer_scheme = HTTPBearer(auto_error=False)


def get_app_settings(request: Request) -> Settings:
    """Return the Settings bound to the FastAPI application."""
    settings: Settings = request.app.state.settings
    return settings


async def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> User:
    """Authenticate the caller via Bearer JWT and load their User record."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise ProblemDetailError(
            status_code=401,
            title="Not authenticated",
            detail="Missing or invalid Bearer authentication credentials.",
            error_type="https://teamflow.dev/problems/not-authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    claims = decode_access_token(credentials.credentials, settings)
    user = (await db.execute(select(User).where(User.id == claims.user_id))).scalar_one_or_none()
    if user is None:
        raise ProblemDetailError(
            status_code=401,
            title="Not authenticated",
            detail="Could not validate access token.",
            error_type="https://teamflow.dev/problems/not-authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    request.state.user_id = str(user.id)
    return user
