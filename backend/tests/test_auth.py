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


async def test_logout_revokes_family_and_clears_cookie(
    test_app: FastAPI,
    client: AsyncClient,
) -> None:
    await client.post(
        "/auth/register",
        json={
            "name": "Logout User",
            "email": "logout@example.com",
            "password": "logout-password-123",
        },
    )
    await client.post(
        "/auth/login",
        json={"email": "logout@example.com", "password": "logout-password-123"},
    )
    raw = client.cookies.get("refresh_token")
    assert raw is not None

    logout_resp = await client.post("/auth/logout")
    assert logout_resp.status_code == 204
    assert "Max-Age=0" in logout_resp.headers["set-cookie"]

    async with AsyncClient(
        transport=ASGITransport(app=test_app),
        base_url="https://test",
    ) as replay:
        after_logout = await replay.post(
            "/auth/refresh",
            headers={"Cookie": f"refresh_token={raw}"},
        )
    assert after_logout.status_code == 401


async def test_profile_and_password_change_revokes_all_refresh_families(
    test_app: FastAPI,
    client: AsyncClient,
) -> None:
    await client.post(
        "/auth/register",
        json={
            "name": "Profile User",
            "email": "profile@example.com",
            "password": "initial-password-123",
        },
    )
    login_a = await client.post(
        "/auth/login",
        json={"email": "profile@example.com", "password": "initial-password-123"},
    )
    access_a = login_a.json()["access_token"]
    refresh_a = client.cookies.get("refresh_token")
    assert refresh_a is not None

    # Log in a second device/session to produce a second token family.
    async with AsyncClient(
        transport=ASGITransport(app=test_app),
        base_url="https://test",
    ) as client_b:
        await client_b.post(
            "/auth/login",
            json={"email": "profile@example.com", "password": "initial-password-123"},
        )
        refresh_b = client_b.cookies.get("refresh_token")
        assert refresh_b is not None

    me_resp = await client.get(
        "/users/me",
        headers={"Authorization": f"Bearer {access_a}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == "profile@example.com"

    patch_resp = await client.patch(
        "/users/me",
        headers={"Authorization": f"Bearer {access_a}"},
        json={"name": "  Updated Name  "},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["name"] == "Updated Name"

    bad_pw = await client.post(
        "/users/me/password",
        headers={"Authorization": f"Bearer {access_a}"},
        json={
            "current_password": "wrong-current-password",
            "new_password": "brand-new-password-456",
        },
    )
    assert bad_pw.status_code == 400
    assert bad_pw.headers["content-type"].startswith("application/problem+json")

    ok_pw = await client.post(
        "/users/me/password",
        headers={"Authorization": f"Bearer {access_a}"},
        json={
            "current_password": "initial-password-123",
            "new_password": "brand-new-password-456",
        },
    )
    assert ok_pw.status_code == 204

    # Both device refresh families must now be invalidated.
    for stale in (refresh_a, refresh_b):
        async with AsyncClient(
            transport=ASGITransport(app=test_app),
            base_url="https://test",
        ) as device:
            resp = await device.post(
                "/auth/refresh",
                headers={"Cookie": f"refresh_token={stale}"},
            )
        assert resp.status_code == 401

    new_login = await client.post(
        "/auth/login",
        json={"email": "profile@example.com", "password": "brand-new-password-456"},
    )
    assert new_login.status_code == 200


async def test_failed_login_rate_limiting_per_ip_and_email(
    client: AsyncClient,
    test_settings: Settings,
) -> None:
    await client.post(
        "/auth/register",
        json={
            "name": "Locked Target",
            "email": "target@example.com",
            "password": "target-password-123",
        },
    )
    await client.post(
        "/auth/register",
        json={
            "name": "Other User",
            "email": "other@example.com",
            "password": "other-password-123",
        },
    )

    for _ in range(test_settings.login_fail_limit):
        resp = await client.post(
            "/auth/login",
            json={"email": "target@example.com", "password": "wrong-password"},
            headers={"X-Forwarded-For": "203.0.113.10"},
        )
        assert resp.status_code == 401

    blocked = await client.post(
        "/auth/login",
        json={"email": "target@example.com", "password": "target-password-123"},
        headers={"X-Forwarded-For": "203.0.113.10"},
    )
    assert blocked.status_code == 429
    assert blocked.headers["content-type"].startswith("application/problem+json")
    assert int(blocked.headers["retry-after"]) >= 1

    # Different email from the same IP or same email from a different IP is not blocked.
    other_email = await client.post(
        "/auth/login",
        json={"email": "other@example.com", "password": "other-password-123"},
        headers={"X-Forwarded-For": "203.0.113.10"},
    )
    assert other_email.status_code == 200

    other_ip = await client.post(
        "/auth/login",
        json={"email": "target@example.com", "password": "target-password-123"},
        headers={"X-Forwarded-For": "203.0.113.99"},
    )
    assert other_ip.status_code == 200


async def test_custom_cookie_path_preserved_across_login_refresh_and_logout(
    db_session: AsyncSession,
    redis_client: object,
    postgres_url: str,
    redis_url: str,
) -> None:
    from collections.abc import AsyncGenerator

    from app.db.redis import get_redis
    from app.db.session import get_db
    from app.main import create_app

    proxy_settings = Settings(
        database_url=postgres_url,
        redis_url=redis_url,
        jwt_secret="test-jwt-secret-key-at-least-32-bytes",
        access_token_expire_minutes=15,
        refresh_token_expire_days=7,
        cookie_secure=True,
        cookie_samesite="lax",
        cookie_path="/api/auth",
    )
    app = create_app(proxy_settings)
    app.state.redis = redis_client

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    async def override_get_redis() -> object:
        return redis_client

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_redis] = override_get_redis

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://test",
    ) as proxy_client:
        await proxy_client.post(
            "/auth/register",
            json={
                "name": "Proxy User",
                "email": "proxy@example.com",
                "password": "proxy-password-123",
            },
        )
        login_resp = await proxy_client.post(
            "/auth/login",
            json={"email": "proxy@example.com", "password": "proxy-password-123"},
        )
        assert login_resp.status_code == 200
        login_cookie = login_resp.headers["set-cookie"]
        assert "Path=/api/auth" in login_cookie
        assert "HttpOnly" in login_cookie
        assert "Secure" in login_cookie
        assert "samesite=lax" in login_cookie.lower()
        assert "Max-Age=604800" in login_cookie

        raw_token = login_cookie.split("refresh_token=", 1)[1].split(";", 1)[0]

        refresh_resp = await proxy_client.post(
            "/auth/refresh",
            headers={"Cookie": f"refresh_token={raw_token}"},
        )
        assert refresh_resp.status_code == 200
        refresh_cookie = refresh_resp.headers["set-cookie"]
        assert "Path=/api/auth" in refresh_cookie
        rotated_token = refresh_cookie.split("refresh_token=", 1)[1].split(";", 1)[0]
        assert rotated_token != raw_token

        logout_resp = await proxy_client.post(
            "/auth/logout",
            headers={"Cookie": f"refresh_token={rotated_token}"},
        )
        assert logout_resp.status_code == 204
        logout_cookie = logout_resp.headers["set-cookie"]
        assert "Path=/api/auth" in logout_cookie
        assert "Max-Age=0" in logout_cookie

        after_logout = await proxy_client.post(
            "/auth/refresh",
            headers={"Cookie": f"refresh_token={rotated_token}"},
        )
        assert after_logout.status_code == 401
