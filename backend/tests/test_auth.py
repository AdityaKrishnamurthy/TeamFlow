import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from app.auth.dependencies import get_current_user
from app.auth.tokens import hash_refresh_token
from app.core.config import Settings
from app.models.user import RefreshToken, User
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def test_register_hashes_password_with_argon2id_and_rejects_duplicate_email(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    response = await client.post(
        "/auth/register",
        json={
            "name": "Aditya",
            "email": "Aditya@Example.com",
            "password": "very-strong-password",
        },
    )
    assert response.status_code == 201
    payload = response.json()
    assert payload["email"] == "aditya@example.com"
    assert payload["name"] == "Aditya"
    assert "password" not in payload
    assert "password_hash" not in payload

    stored = (
        await db_session.execute(select(User).where(User.email == "aditya@example.com"))
    ).scalar_one()
    assert stored.password_hash.startswith("$argon2id$")

    duplicate = await client.post(
        "/auth/register",
        json={
            "name": "Aditya Clone",
            "email": "aditya@example.com",
            "password": "another-strong-password",
        },
    )
    assert duplicate.status_code == 409
    assert duplicate.headers["content-type"].startswith("application/problem+json")


async def test_register_rejects_short_password_with_problem_json(client: AsyncClient) -> None:
    response = await client.post(
        "/auth/register",
        json={"name": "Short", "email": "short@example.com", "password": "short"},
    )
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["status"] == 422
    assert body["title"] == "Validation error"


async def test_login_issues_jwt_and_secure_httponly_cookie(
    client: AsyncClient,
    test_settings: Settings,
) -> None:
    await client.post(
        "/auth/register",
        json={
            "name": "Abhiram",
            "email": "abhiram@example.com",
            "password": "correct-horse-battery",
        },
    )

    login_resp = await client.post(
        "/auth/login",
        json={"email": "ABHIRAM@example.com", "password": "correct-horse-battery"},
    )
    assert login_resp.status_code == 200
    body = login_resp.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 900

    claims = jwt.decode(body["access_token"], test_settings.jwt_secret, algorithms=["HS256"])
    assert claims["sub"] == body["user"]["id"]
    assert "exp" in claims and "iat" in claims and "jti" in claims

    set_cookie = login_resp.headers["set-cookie"]
    assert "refresh_token=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "Secure" in set_cookie
    assert "samesite=lax" in set_cookie.lower()
    assert "Path=/auth" in set_cookie


async def test_login_returns_generic_error_for_wrong_email_or_password(
    client: AsyncClient,
) -> None:
    await client.post(
        "/auth/register",
        json={
            "name": "User",
            "email": "user@example.com",
            "password": "strong-password-123",
        },
    )

    wrong_email = await client.post(
        "/auth/login",
        json={"email": "nobody@example.com", "password": "strong-password-123"},
    )
    wrong_pw = await client.post(
        "/auth/login",
        json={"email": "user@example.com", "password": "wrong-password-123"},
    )
    assert wrong_email.status_code == 401
    assert wrong_pw.status_code == 401
    assert wrong_email.json()["detail"] == wrong_pw.json()["detail"] == "Invalid email or password."


async def test_get_current_user_rejects_expired_and_invalid_tokens(
    test_app: FastAPI,
    client: AsyncClient,
    test_settings: Settings,
) -> None:
    @test_app.get("/_test/whoami")
    async def whoami(user: Annotated[User, Depends(get_current_user)]) -> dict[str, str]:
        return {"id": str(user.id), "email": user.email}

    missing = await client.get("/_test/whoami")
    assert missing.status_code == 401
    assert missing.headers["content-type"].startswith("application/problem+json")

    expired_payload = {
        "sub": str(uuid.uuid4()),
        "iat": int((datetime.now(UTC) - timedelta(minutes=30)).timestamp()),
        "exp": int((datetime.now(UTC) - timedelta(minutes=15)).timestamp()),
        "jti": str(uuid.uuid4()),
    }
    expired_token = jwt.encode(expired_payload, test_settings.jwt_secret, algorithm="HS256")
    expired = await client.get(
        "/_test/whoami",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert expired.status_code == 401
    assert expired.headers["content-type"].startswith("application/problem+json")
    assert expired.json()["title"] == "Token expired"


async def test_refresh_rotation_and_reuse_detection(
    test_app: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    await client.post(
        "/auth/register",
        json={
            "name": "Rotator",
            "email": "rotator@example.com",
            "password": "rotate-password-123",
        },
    )
    login_resp = await client.post(
        "/auth/login",
        json={"email": "rotator@example.com", "password": "rotate-password-123"},
    )
    assert login_resp.status_code == 200
    first_raw = client.cookies.get("refresh_token")
    assert first_raw is not None

    # Verify only the SHA-256 hash is persisted in PostgreSQL.
    stored_first = (
        await db_session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(first_raw))
        )
    ).scalar_one()
    assert stored_first.token_hash != first_raw
    assert stored_first.replaced_by is None

    # Legitimate client rotates the refresh token.
    refresh_resp = await client.post("/auth/refresh")
    assert refresh_resp.status_code == 200
    second_raw = client.cookies.get("refresh_token")
    assert second_raw is not None
    assert second_raw != first_raw

    await db_session.refresh(stored_first)
    assert stored_first.replaced_by is not None

    # Replaying the stolen old token must return 401 AND revoke the entire family.
    async with AsyncClient(
        transport=ASGITransport(app=test_app),
        base_url="https://test",
    ) as attacker:
        reuse_resp = await attacker.post(
            "/auth/refresh",
            headers={"Cookie": f"refresh_token={first_raw}"},
        )
    assert reuse_resp.status_code == 401
    assert reuse_resp.headers["content-type"].startswith("application/problem+json")

    # Now even the valid second token in the same family must be rejected!
    after_reuse = await client.post(
        "/auth/refresh",
        headers={"Cookie": f"refresh_token={second_raw}"},
    )
    assert after_reuse.status_code == 401


async def test_refresh_rejects_missing_and_expired_tokens(
    test_app: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    missing = await client.post("/auth/refresh")
    assert missing.status_code == 401
    assert missing.headers["content-type"].startswith("application/problem+json")

    await client.post(
        "/auth/register",
        json={
            "name": "Expired Refresh",
            "email": "expired-refresh@example.com",
            "password": "strong-password-123",
        },
    )
    await client.post(
        "/auth/login",
        json={"email": "expired-refresh@example.com", "password": "strong-password-123"},
    )
    raw = client.cookies.get("refresh_token")
    assert raw is not None
    row = (
        await db_session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw))
        )
    ).scalar_one()
    row.expires_at = datetime.now(UTC) - timedelta(seconds=10)
    await db_session.commit()

    async with AsyncClient(
        transport=ASGITransport(app=test_app),
        base_url="https://test",
    ) as fresh_client:
        expired = await fresh_client.post(
            "/auth/refresh",
            headers={"Cookie": f"refresh_token={raw}"},
        )
    assert expired.status_code == 401
    assert expired.json()["title"] == "Refresh token expired"
