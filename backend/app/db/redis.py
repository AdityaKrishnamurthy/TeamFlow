from typing import cast

from fastapi import Request
from redis.asyncio import Redis

from app.core.config import get_settings


def create_redis_client(redis_url: str | None = None) -> Redis:
    """Create an async Redis client decoding responses as UTF-8 strings."""
    url = redis_url or get_settings().redis_url
    return cast(Redis, Redis.from_url(url, encoding="utf-8", decode_responses=True))


async def get_redis(request: Request) -> Redis:
    """FastAPI dependency returning the application's async Redis client."""
    client: Redis | None = getattr(request.app.state, "redis", None)
    if client is None:
        settings = request.app.state.settings
        client = create_redis_client(settings.redis_url)
        request.app.state.redis = client
    return client
