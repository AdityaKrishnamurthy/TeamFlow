from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_app_settings
from app.auth.schemas import AuthResponse, LoginRequest, RegisterRequest, UserResponse
from app.auth.service import (
    authenticate_user,
    issue_token_pair,
    register_user,
    rotate_refresh_token,
)
from app.core.config import Settings
from app.db.session import get_db

REFRESH_COOKIE_NAME = "refresh_token"
REFRESH_COOKIE_PATH = "/auth"

router = APIRouter(prefix="/auth", tags=["auth"])


def set_refresh_cookie(response: Response, raw_token: str, settings: Settings) -> None:
    """Attach the rotating refresh token as an httpOnly cookie scoped to /auth."""
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=raw_token,
        max_age=settings.refresh_token_expire_days * 24 * 60 * 60,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserResponse:
    """Register a new user account."""
    user = await register_user(db, name=body.name, email=body.email, password=body.password)
    return UserResponse.model_validate(user)


@router.post("/login", response_model=AuthResponse)
async def login(
    body: LoginRequest,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> AuthResponse:
    """Authenticate a user and issue an access JWT and refresh cookie."""
    user = await authenticate_user(db, email=body.email, password=body.password)
    access_token, expires_in, raw_refresh, _ = await issue_token_pair(
        db,
        user=user,
        settings=settings,
    )
    await db.commit()
    set_refresh_cookie(response, raw_refresh, settings)
    return AuthResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserResponse.model_validate(user),
    )


@router.post("/refresh", response_model=AuthResponse)
async def refresh(
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE_NAME)] = None,
) -> AuthResponse:
    """Rotate a valid refresh cookie or revoke its family on reuse."""
    user, access_token, expires_in, new_raw_refresh = await rotate_refresh_token(
        db,
        raw_token=refresh_token,
        settings=settings,
    )
    set_refresh_cookie(response, new_raw_refresh, settings)
    return AuthResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserResponse.model_validate(user),
    )
