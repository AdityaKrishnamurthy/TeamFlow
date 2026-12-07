import hashlib

from fastapi import Request
from redis.asyncio import Redis

from app.auth.service import normalize_email
from app.core.config import Settings
from app.core.errors import ProblemDetailError


def get_client_ip(request: Request) -> str:
    """Extract client IP address, honoring the first X-Forwarded-For hop if present."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first = forwarded.split(",", 1)[0].strip()
        if first:
            return first
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _failed_login_key(ip: str, email: str) -> str:
    email_digest = hashlib.sha256(normalize_email(email).encode("utf-8")).hexdigest()[:16]
    return f"auth:fail:{ip}:{email_digest}"


async def ensure_login_allowed(
    redis: Redis,
    *,
    ip: str,
    email: str,
    settings: Settings,
) -> None:
    """Reject login attempts with 429 if the IP + email exceeded failed-login limits."""
    key = _failed_login_key(ip, email)
    raw_count = await redis.get(key)
    if raw_count is not None and int(raw_count) >= settings.login_fail_limit:
        ttl = await redis.ttl(key)
        retry_after = max(int(ttl), 1)
        raise ProblemDetailError(
            status_code=429,
            title="Too many failed login attempts",
            detail="Too many failed login attempts. Please wait before trying again.",
            error_type="https://teamflow.dev/problems/too-many-requests",
            headers={"Retry-After": str(retry_after)},
        )


async def record_failed_login(
    redis: Redis,
    *,
    ip: str,
    email: str,
    settings: Settings,
) -> None:
    """Increment the failed-login counter and set the window expiry on the first failure."""
    key = _failed_login_key(ip, email)
    async with redis.pipeline(transaction=True) as pipe:
        pipe.incr(key)
        pipe.expire(key, settings.login_fail_window_seconds, nx=True)
        await pipe.execute()


async def clear_failed_logins(redis: Redis, *, ip: str, email: str) -> None:
    """Clear the failed-login counter after a successful login."""
    await redis.delete(_failed_login_key(ip, email))
