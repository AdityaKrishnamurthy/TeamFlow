from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Request, Response, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_app_settings, get_current_user
from app.auth.rate_limit import (
    clear_failed_logins,
    ensure_login_allowed,
    get_client_ip,
    record_failed_login,
)
from app.auth.schemas import (
    AuthResponse,
    ChangePasswordRequest,
    LoginRequest,
    RegisterRequest,
    UpdateProfileRequest,
    UserResponse,
)
from app.auth.service import (
    authenticate_user,
    change_user_password,
    issue_token_pair,
    logout_family,
    register_user,
    rotate_refresh_token,
    update_user_profile,
)
from app.core.config import Settings
from app.core.errors import ProblemDetailError
from app.db.redis import get_redis
from app.db.session import get_db
from app.models.user import User

REFRESH_COOKIE_NAME = "refresh_token"
REFRESH_COOKIE_PATH = "/auth"

router = APIRouter(prefix="/auth", tags=["auth"])
users_router = APIRouter(prefix="/users", tags=["users"])


def set_refresh_cookie(response: Response, raw_token: str, settings: Settings) -> None:
    """Attach the rotating refresh token as an httpOnly cookie scoped to cookie_path."""
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=raw_token,
        max_age=settings.refresh_token_expire_days * 24 * 60 * 60,
        path=settings.cookie_path,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )


def clear_refresh_cookie(response: Response, settings: Settings) -> None:
    """Clear the refresh cookie from the client."""
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=settings.cookie_path,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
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
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
    redis: Annotated[Redis, Depends(get_redis)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> AuthResponse:
    """Authenticate a user and issue an access JWT and refresh cookie."""
    client_ip = get_client_ip(request)
    await ensure_login_allowed(redis, ip=client_ip, email=body.email, settings=settings)

    try:
        user = await authenticate_user(db, email=body.email, password=body.password)
    except ProblemDetailError:
        await record_failed_login(redis, ip=client_ip, email=body.email, settings=settings)
        raise

    await clear_failed_logins(redis, ip=client_ip, email=body.email)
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


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE_NAME)] = None,
) -> None:
    """Revoke the active refresh token family and clear the refresh cookie."""
    await logout_family(db, raw_token=refresh_token)
    clear_refresh_cookie(response, settings)


@users_router.get("/me", response_model=UserResponse)
async def read_me(
    current_user: Annotated[User, Depends(get_current_user)],
) -> UserResponse:
    """Return the authenticated user's profile."""
    return UserResponse.model_validate(current_user)


@users_router.patch("/me", response_model=UserResponse)
async def update_me(
    body: UpdateProfileRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserResponse:
    """Update the authenticated user's profile."""
    updated = await update_user_profile(db, user=current_user, name=body.name)
    return UserResponse.model_validate(updated)


@users_router.post("/me/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    body: ChangePasswordRequest,
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> None:
    """Change the authenticated user's password and revoke all refresh families."""
    await change_user_password(
        db,
        user=current_user,
        current_password=body.current_password,
        new_password=body.new_password,
    )
    clear_refresh_cookie(response, settings)
