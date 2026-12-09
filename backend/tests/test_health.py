from app.core.config import Settings
from app.main import create_app
from httpx import ASGITransport, AsyncClient


async def test_health_returns_ok_and_version() -> None:
    app = create_app(Settings(app_version="0.1.0-test"))
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.1.0-test"}


def test_production_refuses_default_jwt_secret() -> None:
    import pytest
    from app.core.config import Settings
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(environment="production", _env_file=None)
    with pytest.raises(ValidationError, match="COOKIE_SECURE"):
        Settings(cookie_samesite="none", cookie_secure=False, _env_file=None)
    ok = Settings(
        environment="production", jwt_secret="x" * 40, cookie_samesite="none", _env_file=None
    )
    assert ok.cookie_samesite == "none"
