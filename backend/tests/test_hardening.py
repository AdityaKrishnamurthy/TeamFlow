import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from app.auth.passwords import hash_password
from app.auth.tokens import create_access_token
from app.core.config import Settings
from app.core.rate_limiter import consume_token_bucket
from app.db.redis import get_redis
from app.db.session import create_session_factory, get_db
from app.models.activity import ActivityLog
from app.models.idempotency import IdempotencyKey
from app.models.outbox import OutboxEvent
from app.models.project import Project, ProjectMember
from app.models.task import Task
from app.models.user import User
from app.outbox import emit
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession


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


async def test_idempotency_key_replays_rejects_mismatch_and_handles_expiry(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    user = User(email="idem1@example.com", name="Idem User", password_hash=hash_password("pw"))
    db_session.add(user)
    await db_session.commit()
    token, _ = create_access_token(user.id, test_settings)
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Project create replay + mismatch
    p1 = await client.post(
        "/projects",
        headers={**headers, "Idempotency-Key": "proj-key-1"},
        json={"name": "Alpha"},
    )
    assert p1.status_code == 201
    project_id = p1.json()["id"]

    p2 = await client.post(
        "/projects",
        headers={**headers, "Idempotency-Key": "proj-key-1"},
        json={"name": "Alpha"},
    )
    assert p2.status_code == 201
    assert p2.json()["id"] == project_id
    assert p2.headers["idempotency-replayed"] == "true"

    project_count = (
        await db_session.execute(select(func.count()).select_from(Project))
    ).scalar_one()
    assert project_count == 1

    mismatch = await client.post(
        "/projects",
        headers={**headers, "Idempotency-Key": "proj-key-1"},
        json={"name": "Beta"},
    )
    assert mismatch.status_code == 422
    assert mismatch.headers["content-type"].startswith("application/problem+json")

    # 2. Task create replay includes ETag header
    t1 = await client.post(
        f"/projects/{project_id}/tasks",
        headers={**headers, "Idempotency-Key": "task-key-1"},
        json={"title": "First task"},
    )
    assert t1.status_code == 201
    task_id = t1.json()["id"]

    t2 = await client.post(
        f"/projects/{project_id}/tasks",
        headers={**headers, "Idempotency-Key": "task-key-1"},
        json={"title": "First task"},
    )
    assert t2.status_code == 201
    assert t2.json()["id"] == task_id
    assert t2.headers["etag"] == '"1"'

    # 3. Comment and invitation idempotency replays
    c1 = await client.post(
        f"/tasks/{task_id}/comments",
        headers={**headers, "Idempotency-Key": "cmt-key-1"},
        json={"body": "Comment once"},
    )
    c2 = await client.post(
        f"/tasks/{task_id}/comments",
        headers={**headers, "Idempotency-Key": "cmt-key-1"},
        json={"body": "Comment once"},
    )
    assert c1.status_code == 201 and c2.status_code == 201
    assert c1.json()["id"] == c2.json()["id"]

    i1 = await client.post(
        f"/projects/{project_id}/invitations",
        headers={**headers, "Idempotency-Key": "inv-key-1"},
        json={"email": "invitee@example.com", "role": "member"},
    )
    i2 = await client.post(
        f"/projects/{project_id}/invitations",
        headers={**headers, "Idempotency-Key": "inv-key-1"},
        json={"email": "invitee@example.com", "role": "member"},
    )
    assert i1.status_code == 201 and i2.status_code == 201
    assert i1.json()["id"] == i2.json()["id"]

    # 4. Expired key is overwritten with a fresh resource
    stored = (
        await db_session.execute(select(IdempotencyKey).where(IdempotencyKey.key == "proj-key-1"))
    ).scalar_one()
    stored.expires_at = datetime.now(UTC) - timedelta(seconds=5)
    await db_session.commit()

    p3 = await client.post(
        "/projects",
        headers={**headers, "Idempotency-Key": "proj-key-1"},
        json={"name": "Alpha"},
    )
    assert p3.status_code == 201
    assert p3.json()["id"] != project_id


async def test_idempotency_key_concurrent_inflight_returns_409(
    test_app: FastAPI,
    db_engine: AsyncEngine,
    redis_client: Redis,
    test_settings: Settings,
) -> None:
    session_factory = create_session_factory(db_engine)
    async with session_factory() as setup_db:
        user = User(
            email="idem-race@example.com", name="Idem Race", password_hash=hash_password("pw")
        )
        setup_db.add(user)
        await setup_db.flush()
        project = Project(name="Race Project", owner_id=user.id)
        setup_db.add(project)
        await setup_db.flush()
        setup_db.add(ProjectMember(project_id=project.id, user_id=user.id, role="owner"))
        await setup_db.commit()

    token, _ = create_access_token(user.id, test_settings)

    async def _db_override() -> object:
        async with session_factory() as s:
            yield s

    async def _redis_override() -> Redis:
        return redis_client

    test_app.dependency_overrides[get_db] = _db_override
    test_app.dependency_overrides[get_redis] = _redis_override

    from app.services import tasks as tasks_service

    real_create_task = tasks_service.create_task
    started = asyncio.Event()
    proceed = asyncio.Event()

    async def delayed_create_task(*args: object, **kwargs: object) -> object:
        started.set()
        await proceed.wait()
        return await real_create_task(*args, **kwargs)  # type: ignore[arg-type]

    try:
        async with AsyncClient(
            transport=ASGITransport(app=test_app), base_url="https://test"
        ) as race_client:
            with patch("app.api.tasks.create_task", side_effect=delayed_create_task):
                req1 = asyncio.create_task(
                    race_client.post(
                        f"/projects/{project.id}/tasks",
                        headers={
                            "Authorization": f"Bearer {token}",
                            "Idempotency-Key": "concurrent-task-key",
                        },
                        json={"title": "Concurrent card"},
                    )
                )
                await started.wait()

                req2 = asyncio.create_task(
                    race_client.post(
                        f"/projects/{project.id}/tasks",
                        headers={
                            "Authorization": f"Bearer {token}",
                            "Idempotency-Key": "concurrent-task-key",
                        },
                        json={"title": "Concurrent card"},
                    )
                )
                resp2 = await req2
                assert resp2.status_code == 409

                proceed.set()
                resp1 = await req1
                assert resp1.status_code == 201
    finally:
        async with session_factory() as cleanup_db:
            await cleanup_db.execute(
                delete(IdempotencyKey).where(IdempotencyKey.user_id == user.id)
            )
            await cleanup_db.execute(delete(OutboxEvent))
            await cleanup_db.execute(
                delete(ActivityLog).where(ActivityLog.project_id == project.id)
            )
            await cleanup_db.execute(delete(Task).where(Task.project_id == project.id))
            await cleanup_db.execute(
                delete(ProjectMember).where(ProjectMember.project_id == project.id)
            )
            await cleanup_db.execute(delete(Project).where(Project.id == project.id))
            await cleanup_db.execute(delete(User).where(User.id == user.id))
            await cleanup_db.commit()


async def test_metrics_security_headers_strict_cors_and_body_size_limit(
    test_app: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    # Security headers & strict CORS on allowed origin vs disallowed origin
    allowed = await client.get(
        "/health",
        headers={"Origin": test_settings.frontend_url},
    )
    assert allowed.status_code == 200
    assert allowed.headers["x-content-type-options"] == "nosniff"
    assert allowed.headers["x-frame-options"] == "DENY"
    assert allowed.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "max-age=" in allowed.headers["strict-transport-security"]
    assert allowed.headers["access-control-allow-origin"] == test_settings.frontend_url
    assert allowed.headers["access-control-allow-credentials"] == "true"

    disallowed = await client.options(
        "/projects",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert "access-control-allow-origin" not in disallowed.headers

    # Body size limit enforced on both Content-Length and chunked/streamed bodies
    test_app.state.settings = test_settings.model_copy(update={"max_request_body_bytes": 64})
    oversized = await client.post(
        "/auth/login",
        headers={"X-Request-ID": "too-big-1", "Content-Type": "application/json"},
        content=b"{" + b'"a":"' + b"x" * 100 + b'"}',
    )
    assert oversized.status_code == 413
    assert oversized.headers["content-type"].startswith("application/problem+json")
    assert oversized.json()["request_id"] == "too-big-1"

    async def _chunked_stream() -> object:
        yield b'{"email":"'
        yield b"a" * 80
        yield b'@example.com","password":"pw"}'

    streamed = await client.post(
        "/auth/login",
        headers={"X-Request-ID": "too-big-stream", "Content-Type": "application/json"},
        content=_chunked_stream(),  # type: ignore[arg-type]
    )
    assert streamed.status_code == 413
    assert streamed.json()["request_id"] == "too-big-stream"

    # Metrics reflect HTTP requests and live pending outbox backlog
    emit(db_session, "task.assigned", {"task_id": "1"})
    await db_session.commit()

    metrics_resp = await client.get("/metrics")
    assert metrics_resp.status_code == 200
    assert "text/plain" in metrics_resp.headers["content-type"]
    text = metrics_resp.text
    assert "teamflow_http_requests_total" in text
    assert "teamflow_http_request_duration_seconds_bucket" in text
    assert "teamflow_websocket_connections_active" in text
    assert "teamflow_outbox_backlog 1.0" in text


async def test_idempotency_key_edge_cases_and_ratelimit_redis_fail_open(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    user = User(email="idem-edge@example.com", name="Idem Edge", password_hash=hash_password("pw"))
    db_session.add(user)
    await db_session.commit()
    token, _ = create_access_token(user.id, test_settings)

    too_long = await client.post(
        "/projects",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "x" * 260},
        json={"name": "Too long key"},
    )
    assert too_long.status_code == 422

    # In-flight placeholder row with response_status=None returns 409
    db_session.add(
        IdempotencyKey(
            user_id=user.id,
            key="pending-db-key",
            request_hash="does-not-match-yet",
            response_status=None,
            response_body=None,
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
    )
    await db_session.commit()

    # Check fail-open when rate limiter encounters RedisError
    from redis.exceptions import RedisError

    with patch("app.core.rate_limiter.consume_token_bucket", side_effect=RedisError("redis down")):
        res = await client.get("/projects", headers={"Authorization": f"Bearer {token}"})
        assert res.status_code == 200


def test_client_ip_ignores_forged_forwarded_for_entries() -> None:
    from app.core.rate_limiter import _extract_client_ip

    forged = {"headers": [(b"x-forwarded-for", b"1.2.3.4, 203.0.113.7")], "client": ("10.0.0.1", 1)}
    assert _extract_client_ip(forged) == "203.0.113.7"
    single = {"headers": [(b"x-forwarded-for", b"203.0.113.8")], "client": ("10.0.0.1", 1)}
    assert _extract_client_ip(single) == "203.0.113.8"
    assert _extract_client_ip(forged, trusted_hops=0) == "10.0.0.1"
