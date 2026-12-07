import uuid

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient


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
