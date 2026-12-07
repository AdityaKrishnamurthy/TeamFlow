from collections.abc import AsyncGenerator, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from app.core.config import Settings
from app.db.session import create_engine, get_db
from app.main import create_app
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from testcontainers.community.postgres import PostgresContainer

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _run_migrations(url: str) -> None:
    alembic_cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(alembic_cfg, "head")


@pytest.fixture(scope="session")
def postgres_url() -> Iterator[str]:
    """Start a real PostgreSQL 16 container for the test session and migrate it."""
    with PostgresContainer("postgres:16-alpine", driver="asyncpg") as container:
        url = container.get_connection_url()
        # Run Alembic in a worker thread so asyncio.run() inside env.py
        # does not clear pytest-asyncio's MainThread event loop.
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(_run_migrations, url).result()
        yield url


@pytest.fixture(scope="session")
async def db_engine(postgres_url: str) -> AsyncGenerator[AsyncEngine, None]:
    """Create a session-scoped async SQLAlchemy engine pointing at Testcontainers Postgres."""
    engine = create_engine(postgres_url)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncGenerator[AsyncSession, None]:
    """Provide a database session wrapped in a transaction that rolls back after each test."""
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            autoflush=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()


@pytest.fixture
def test_settings(postgres_url: str) -> Settings:
    """Provide deterministic test settings."""
    return Settings(
        database_url=postgres_url,
        jwt_secret="test-jwt-secret-key-at-least-32-bytes",
        access_token_expire_minutes=15,
        refresh_token_expire_days=7,
        cookie_secure=True,
    )


@pytest.fixture
def test_app(db_session: AsyncSession, test_settings: Settings) -> FastAPI:
    """Create a FastAPI app instance wired to the rolled-back test DB session."""
    app = create_app(test_settings)

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    return app


@pytest.fixture
async def client(test_app: FastAPI) -> AsyncGenerator[AsyncClient, None]:
    """Async HTTP client over HTTPS so Secure cookies are stored and replayed."""
    transport = ASGITransport(app=test_app)
    async with AsyncClient(transport=transport, base_url="https://test") as async_client:
        yield async_client
