import json
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any
from weakref import WeakKeyDictionary

from redis.asyncio import Redis
from redis.exceptions import RedisError
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.auth.tokens import decode_access_token
from app.core.config import Settings, get_settings
from app.core.errors import ProblemDetailError
from app.core.request_id import get_request_id

logger = logging.getLogger("teamflow.ratelimit")

_TOKEN_BUCKET_LUA = """
local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local refill_rate = tonumber(ARGV[2])
local now = tonumber(ARGV[3])
local requested = tonumber(ARGV[4])
local ttl = tonumber(ARGV[5])

local bucket = redis.call('HMGET', key, 'tokens', 'ts')
local tokens = tonumber(bucket[1])
local last_ts = tonumber(bucket[2])
if tokens == nil then
    tokens = capacity
    last_ts = now
else
    local elapsed = math.max(0, now - last_ts)
    tokens = math.min(capacity, tokens + elapsed * refill_rate)
    last_ts = now
end

local allowed = 0
local retry_after = 0
if tokens >= requested then
    allowed = 1
    tokens = tokens - requested
else
    retry_after = math.ceil((requested - tokens) / refill_rate)
end

redis.call('HSET', key, 'tokens', tostring(tokens), 'ts', tostring(last_ts))
redis.call('EXPIRE', key, ttl)

local reset_seconds = math.ceil((capacity - tokens) / refill_rate)
return { allowed, math.floor(tokens), retry_after, reset_seconds }
"""


@dataclass(frozen=True, slots=True)
class RateLimitResult:
    """Outcome of an atomic Redis token-bucket check."""

    allowed: bool
    limit: int
    remaining: int
    retry_after: int
    reset_seconds: int


def _extract_client_ip(scope: Scope, trusted_hops: int = 1) -> str:
    """Return the client IP as seen by the trusted proxy in front of the API.

    Proxies append to X-Forwarded-For, so only the rightmost ``trusted_hops``
    entries are written by infrastructure we trust. The leftmost entries are
    whatever the client sent and could be forged to dodge rate limits.
    """
    if trusted_hops > 0:
        for key, value in scope.get("headers", ()):
            if key.lower() == b"x-forwarded-for":
                raw = bytes(value).decode("latin-1")
                hops = [h.strip() for h in raw.split(",") if h.strip()]
                if hops:
                    return hops[-min(trusted_hops, len(hops))]
    client = scope.get("client")
    if client and client[0]:
        return str(client[0])
    return "unknown"


def _extract_bearer_user_id(scope: Scope, settings: Settings) -> str | None:
    for key, value in scope.get("headers", ()):
        if key.lower() == b"authorization":
            raw = value.decode("latin-1")
            if raw.lower().startswith("bearer "):
                token = raw[7:].strip()
                if not token:
                    return None
                try:
                    claims = decode_access_token(token, settings)
                except ProblemDetailError:
                    return None
                return str(claims.user_id)
    return None


def _select_bucket(
    *,
    method: str,
    path: str,
    scope: Scope,
    settings: Settings,
) -> tuple[str, int] | None:
    if method == "OPTIONS" or path in {"/health", "/metrics"}:
        return None

    client_ip = _extract_client_ip(scope, settings.trusted_proxy_hops)
    if path.startswith("/auth"):
        return f"rl:auth:ip:{client_ip}", settings.rate_limit_auth_per_minute

    user_id = _extract_bearer_user_id(scope, settings)
    identity = f"user:{user_id}" if user_id is not None else f"ip:{client_ip}"
    if method in {"POST", "PUT", "PATCH", "DELETE"}:
        return f"rl:write:{identity}", settings.rate_limit_write_per_minute
    return f"rl:read:{identity}", settings.rate_limit_read_per_minute


_SCRIPT_CACHE: WeakKeyDictionary[Redis, Any] = WeakKeyDictionary()


async def consume_token_bucket(
    redis: Redis,
    *,
    key: str,
    capacity: int,
    window_seconds: int = 60,
    now: float | None = None,
) -> RateLimitResult:
    """Atomically evaluate and consume 1 token from a Redis Lua token bucket."""
    refill_rate = capacity / float(window_seconds)
    ttl = max(window_seconds * 2, 120)
    current_ts = time.time() if now is None else now
    script = _SCRIPT_CACHE.get(redis)
    if script is None:
        script = redis.register_script(_TOKEN_BUCKET_LUA)
        _SCRIPT_CACHE[redis] = script
    raw = await script(
        keys=[key],
        args=[capacity, refill_rate, current_ts, 1, ttl],
    )
    allowed = int(raw[0]) == 1
    remaining = max(0, int(raw[1]))
    retry_after = max(0, int(raw[2]))
    reset_seconds = max(0, int(raw[3]))
    return RateLimitResult(
        allowed=allowed,
        limit=capacity,
        remaining=remaining,
        retry_after=retry_after,
        reset_seconds=reset_seconds,
    )


class RateLimitMiddleware:
    """Pure ASGI middleware applying tiered Redis Lua token-bucket rate limits."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        fastapi_app = scope.get("app")
        settings: Settings = (
            getattr(getattr(fastapi_app, "state", None), "settings", None) or get_settings()
        )
        redis: Redis | None = getattr(getattr(fastapi_app, "state", None), "redis", None)
        if redis is None:
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", "GET")).upper()
        path = str(scope.get("path", ""))
        selected = _select_bucket(method=method, path=path, scope=scope, settings=settings)
        if selected is None:
            await self.app(scope, receive, send)
            return

        bucket_key, capacity = selected
        try:
            outcome = await consume_token_bucket(redis, key=bucket_key, capacity=capacity)
        except RedisError as exc:
            logger.warning("Rate limit check skipped due to Redis error: %s", exc)
            await self.app(scope, receive, send)
            return

        rl_headers = [
            (b"ratelimit-limit", str(outcome.limit).encode("ascii")),
            (b"ratelimit-remaining", str(outcome.remaining).encode("ascii")),
            (b"ratelimit-reset", str(outcome.reset_seconds).encode("ascii")),
        ]

        if not outcome.allowed:
            retry_after = max(1, outcome.retry_after)
            state = scope.get("state", {})
            request_id = str(state.get("request_id") or get_request_id() or uuid.uuid4())
            payload = json.dumps(
                {
                    "type": "https://teamflow.dev/problems/rate-limit-exceeded",
                    "title": "Rate limit exceeded",
                    "status": 429,
                    "detail": f"Rate limit exceeded. Retry after {retry_after} seconds.",
                    "instance": path,
                    "request_id": request_id,
                }
            ).encode("utf-8")
            headers = [
                (b"content-type", b"application/problem+json"),
                (b"content-length", str(len(payload)).encode("ascii")),
                (b"retry-after", str(retry_after).encode("ascii")),
                (b"x-request-id", request_id.encode("ascii")),
                *rl_headers,
            ]
            await send({"type": "http.response.start", "status": 429, "headers": headers})
            await send({"type": "http.response.body", "body": payload})
            return

        async def send_with_rate_limit(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", ()))
                headers.extend(rl_headers)
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_rate_limit)
