import json
import logging
import uuid

import pytest
from app.auth.passwords import hash_password
from app.models.user import User
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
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
