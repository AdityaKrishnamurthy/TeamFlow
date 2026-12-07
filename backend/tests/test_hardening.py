import json
import logging
import uuid

import pytest
from app.auth.passwords import hash_password
from app.auth.tokens import create_access_token
from app.core.config import Settings
from app.core.rate_limiter import consume_token_bucket
from app.models.user import User
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession


async def test_request_id_header_echo_validation_and_generation(client: AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.status_code == 200
    generated = resp.headers["x-request-id"]
    uuid.UUID(generated)

    custom_id = "req-trace-abc-123"
    echoed = await client.get("/health", headers={"X-Request-ID": custom_id})
    assert echoed.headers["x-request-id"] == custom_id

    unsafe = await client.get("/health", headers={"X-Request-ID": "bad id with spaces"})
    assert unsafe.headers["x-request-id"] != "bad id with spaces"
    uuid.UUID(unsafe.headers["x-request-id"])


async def test_rfc7807_problem_json_includes_request_id_and_hides_500_tracebacks(
    test_app: FastAPI,
    client: AsyncClient,
) -> None:
    # 404 from unknown route (Starlette HTTPException)
    not_found = await client.get("/does-not-exist", headers={"X-Request-ID": "err-404-id"})
    assert not_found.status_code == 404
    assert not_found.headers["content-type"].startswith("application/problem+json")
    assert not_found.json()["request_id"] == "err-404-id"

    # 422 from RequestValidationError
    invalid = await client.post(
        "/auth/login",
        headers={"X-Request-ID": "err-422-id"},
        json={"email": "not-an-email"},
    )
    assert invalid.status_code == 422
    assert invalid.headers["content-type"].startswith("application/problem+json")
    assert invalid.json()["request_id"] == "err-422-id"

    # 500 unhandled exception must hide internal traceback and still return request_id
    @test_app.get("/_test/boom")
    async def _boom() -> None:
        raise RuntimeError("sensitive internal db connection string")

    async with AsyncClient(
        transport=ASGITransport(app=test_app, raise_app_exceptions=False),
        base_url="https://test",
    ) as raw_client:
        boom_resp = await raw_client.get("/_test/boom", headers={"X-Request-ID": "err-500-id"})
    assert boom_resp.status_code == 500
    assert boom_resp.headers["content-type"].startswith("application/problem+json")
    assert boom_resp.headers["x-request-id"] == "err-500-id"
    body = boom_resp.json()
    assert body["request_id"] == "err-500-id"
    assert body["title"] == "Internal server error"
    assert "sensitive internal" not in boom_resp.text
    assert "Traceback" not in boom_resp.text


async def test_structured_json_request_logs_omit_secrets_and_include_metadata(
    client: AsyncClient,
    db_session: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret_password = "super-secret-password-987"
    user = User(
        email="logtest@example.com",
        name="Log Tester",
        password_hash=hash_password(secret_password),
    )
    db_session.add(user)
    await db_session.commit()

    caplog.clear()
    with caplog.at_level(logging.INFO, logger="teamflow.access"):
        login_resp = await client.post(
            "/auth/login",
            headers={"X-Request-ID": "log-login-1"},
            json={"email": "logtest@example.com", "password": secret_password},
        )
        assert login_resp.status_code == 200
        access_token = login_resp.json()["access_token"]

        proj_resp = await client.get(
            "/projects",
            headers={
                "X-Request-ID": "log-proj-1",
                "Authorization": f"Bearer {access_token}",
            },
        )
        assert proj_resp.status_code == 200

    records = [
        json.loads(rec.getMessage()) for rec in caplog.records if rec.name == "teamflow.access"
    ]
    assert len(records) >= 2

    login_log = next(r for r in records if r["request_id"] == "log-login-1")
    assert login_log["event"] == "http_request"
    assert login_log["method"] == "POST"
    assert login_log["route"] == "/auth/login"
    assert login_log["status"] == 200
    assert isinstance(login_log["duration_ms"], float)

    proj_log = next(r for r in records if r["request_id"] == "log-proj-1")
    assert proj_log["event"] == "http_request"
    assert proj_log["method"] == "GET"
    assert proj_log["route"] == "/projects"
    assert proj_log["status"] == 200
    assert proj_log["user_id"] == str(user.id)

    raw_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert secret_password not in raw_logs
    assert access_token not in raw_logs
    assert "refresh_token" not in raw_logs


async def test_auth_rate_limit_blocks_11th_request_with_retry_after_and_problem_json(
    client: AsyncClient,
) -> None:
    headers_base = {"X-Forwarded-For": "203.0.113.50"}
    for i in range(10):
        resp = await client.post(
            "/auth/login",
            headers={**headers_base, "X-Request-ID": f"rl-auth-{i}"},
            json={"email": f"nobody-{i}@example.com", "password": "wrong-password-123"},
        )
        assert resp.status_code == 401
        assert resp.headers["ratelimit-limit"] == "10"
        assert resp.headers["ratelimit-remaining"] == str(9 - i)

    blocked = await client.post(
        "/auth/login",
        headers={**headers_base, "X-Request-ID": "rl-auth-11"},
        json={"email": "nobody-10@example.com", "password": "wrong-password-123"},
    )
    assert blocked.status_code == 429
    assert blocked.headers["content-type"].startswith("application/problem+json")
    assert blocked.headers["x-request-id"] == "rl-auth-11"
    assert int(blocked.headers["retry-after"]) >= 1
    assert blocked.headers["ratelimit-limit"] == "10"
    assert blocked.headers["ratelimit-remaining"] == "0"
    assert blocked.json()["request_id"] == "rl-auth-11"

    # Different IP is unaffected
    other_ip = await client.post(
        "/auth/login",
        headers={"X-Forwarded-For": "203.0.113.51"},
        json={"email": "nobody-other@example.com", "password": "wrong-password-123"},
    )
    assert other_ip.status_code == 401
    assert other_ip.headers["ratelimit-remaining"] == "9"


async def test_read_write_buckets_and_token_refill(
    client: AsyncClient,
    db_session: AsyncSession,
    redis_client: Redis,
    test_settings: Settings,
) -> None:
    user = User(email="rl-user@example.com", name="RL User", password_hash=hash_password("pw"))
    db_session.add(user)
    await db_session.commit()
    token, _ = create_access_token(user.id, test_settings)

    read_resp = await client.get("/projects", headers={"Authorization": f"Bearer {token}"})
    assert read_resp.status_code == 200
    assert read_resp.headers["ratelimit-limit"] == "600"
    assert read_resp.headers["ratelimit-remaining"] == "599"

    write_resp = await client.post(
        "/projects",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": "RL Project"},
    )
    assert write_resp.status_code == 201
    assert write_resp.headers["ratelimit-limit"] == "120"
    assert write_resp.headers["ratelimit-remaining"] == "119"

    # Verify token refill math in Lua script across advancing timestamps
    t0 = 1_700_000_000.0
    for _ in range(2):
        r = await consume_token_bucket(
            redis_client, key="rl:test:refill", capacity=2, window_seconds=60, now=t0
        )
        assert r.allowed is True
    denied = await consume_token_bucket(
        redis_client, key="rl:test:refill", capacity=2, window_seconds=60, now=t0
    )
    assert denied.allowed is False
    assert denied.retry_after >= 1

    # Advance 31s -> 1 token refilled
    refilled = await consume_token_bucket(
        redis_client, key="rl:test:refill", capacity=2, window_seconds=60, now=t0 + 31.0
    )
    assert refilled.allowed is True
