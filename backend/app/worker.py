from typing import Any

from arq import cron
from arq.connections import RedisSettings
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.db.redis import create_redis_client
from app.db.session import create_engine, create_session_factory
from app.services.outbox_handlers import build_outbox_handlers
from app.services.outbox_relay import OutboxHandler, relay_once


def build_default_handlers(settings: Settings) -> dict[str, OutboxHandler]:
    """Return the event handler registry for email delivery and Redis pub/sub."""
    return build_outbox_handlers(settings)


async def relay_outbox_job(ctx: dict[str, Any]) -> int:
    """Periodic arq cron job relaying pending outbox events."""
    session_factory: async_sessionmaker[AsyncSession] = ctx["session_factory"]
    redis: Redis = ctx["redis"]
    handlers: dict[str, OutboxHandler] = ctx["handlers"]
    return await relay_once(session_factory, handlers=handlers, redis=redis)


async def startup(ctx: dict[str, Any]) -> None:
    """Initialize SQLAlchemy engine, session factory, and Redis client for arq worker."""
    settings = get_settings()
    engine: AsyncEngine = create_engine(settings.database_url)
    ctx["settings"] = settings
    ctx["engine"] = engine
    ctx["session_factory"] = create_session_factory(engine)
    ctx["redis"] = create_redis_client(settings.redis_url)
    ctx["handlers"] = build_default_handlers(settings)


async def shutdown(ctx: dict[str, Any]) -> None:
    """Dispose database engine and close Redis client cleanly on worker shutdown."""
    redis: Redis | None = ctx.get("redis")
    if redis is not None:
        await redis.aclose()
    engine: AsyncEngine | None = ctx.get("engine")
    if engine is not None:
        await engine.dispose()


class WorkerSettings:
    """arq worker configuration launched via `uv run arq app.worker.WorkerSettings`."""

    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    on_startup = startup
    on_shutdown = shutdown
    cron_jobs = [cron(relay_outbox_job, second=set(range(60)), run_at_startup=True)]
