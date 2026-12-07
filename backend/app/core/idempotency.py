import hashlib
import json
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ProblemDetailError
from app.models.idempotency import IdempotencyKey

IDEMPOTENCY_TTL = timedelta(hours=24)
INFLIGHT_LOCK_TTL_SECONDS = 30


def compute_request_hash(request: Request, body: BaseModel) -> str:
    """Compute a deterministic SHA-256 digest of method, path, and canonical JSON body."""
    canonical_body = json.dumps(
        body.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    )
    payload = f"{request.method.upper()}:{request.url.path}:{canonical_body}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _build_replay_response(
    *,
    status_code: int,
    body: dict[str, Any] | list[Any] | None,
    extra_headers: dict[str, str] | None = None,
) -> JSONResponse:
    headers = {"Idempotency-Replayed": "true"}
    if extra_headers:
        headers.update(extra_headers)
    return JSONResponse(status_code=status_code, content=body, headers=headers)


async def execute_idempotent[TModel: BaseModel](
    *,
    request: Request,
    db: AsyncSession,
    redis: Redis,
    user_id: uuid.UUID,
    idempotency_key: str | None,
    request_body: BaseModel,
    status_code: int,
    execute: Callable[[], Awaitable[TModel]],
    headers_from_payload: Callable[[dict[str, Any]], dict[str, str]] | None = None,
) -> TModel | JSONResponse:
    """Guarantee at-most-once execution for create POST endpoints keyed by Idempotency-Key."""
    if idempotency_key is None or not idempotency_key.strip():
        return await execute()

    normalized_key = idempotency_key.strip()
    if len(normalized_key) > 255:
        raise ProblemDetailError(
            status_code=422,
            title="Invalid Idempotency-Key",
            detail="Idempotency-Key header must be at most 255 characters.",
            error_type="https://teamflow.dev/problems/validation-error",
        )

    req_hash = compute_request_hash(request, request_body)
    now = datetime.now(UTC)

    existing = (
        await db.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.user_id == user_id,
                IdempotencyKey.key == normalized_key,
            )
        )
    ).scalar_one_or_none()

    if existing is not None:
        if existing.expires_at > now:
            if existing.request_hash != req_hash:
                raise ProblemDetailError(
                    status_code=422,
                    title="Idempotency key mismatch",
                    detail="Idempotency-Key was already used with a different request payload.",
                    error_type="https://teamflow.dev/problems/idempotency-key-mismatch",
                )
            if existing.response_status is not None:
                replay_headers = (
                    headers_from_payload(existing.response_body)
                    if headers_from_payload and isinstance(existing.response_body, dict)
                    else None
                )
                return _build_replay_response(
                    status_code=existing.response_status,
                    body=existing.response_body,
                    extra_headers=replay_headers,
                )
            raise ProblemDetailError(
                status_code=409,
                title="Request in progress",
                detail="A request with this Idempotency-Key is currently in progress.",
                error_type="https://teamflow.dev/problems/idempotency-in-progress",
            )
        await db.execute(delete(IdempotencyKey).where(IdempotencyKey.id == existing.id))
        await db.flush()

    lock_key = (
        f"idem:inflight:{user_id}:{hashlib.sha256(normalized_key.encode('utf-8')).hexdigest()}"
    )
    acquired = await redis.set(lock_key, req_hash, ex=INFLIGHT_LOCK_TTL_SECONDS, nx=True)
    if not acquired:
        locked_hash = await redis.get(lock_key)
        if locked_hash is not None and str(locked_hash) != req_hash:
            raise ProblemDetailError(
                status_code=422,
                title="Idempotency key mismatch",
                detail="Idempotency-Key is already in progress with a different request payload.",
                error_type="https://teamflow.dev/problems/idempotency-key-mismatch",
            )
        raise ProblemDetailError(
            status_code=409,
            title="Request in progress",
            detail="A request with this Idempotency-Key is currently in progress.",
            error_type="https://teamflow.dev/problems/idempotency-in-progress",
        )

    try:
        result = await execute()
        serialized = result.model_dump(mode="json")
        record = IdempotencyKey(
            user_id=user_id,
            key=normalized_key,
            request_hash=req_hash,
            response_status=status_code,
            response_body=serialized,
            expires_at=datetime.now(UTC) + IDEMPOTENCY_TTL,
        )
        db.add(record)
        try:
            await db.commit()
        except IntegrityError as exc:
            await db.rollback()
            concurrent = (
                await db.execute(
                    select(IdempotencyKey).where(
                        IdempotencyKey.user_id == user_id,
                        IdempotencyKey.key == normalized_key,
                    )
                )
            ).scalar_one_or_none()
            if concurrent is not None and concurrent.response_status is not None:
                if concurrent.request_hash != req_hash:
                    raise ProblemDetailError(
                        status_code=422,
                        title="Idempotency key mismatch",
                        detail="Idempotency-Key was already used with a different request payload.",
                        error_type="https://teamflow.dev/problems/idempotency-key-mismatch",
                    ) from exc
                replay_headers = (
                    headers_from_payload(concurrent.response_body)
                    if headers_from_payload and isinstance(concurrent.response_body, dict)
                    else None
                )
                return _build_replay_response(
                    status_code=concurrent.response_status,
                    body=concurrent.response_body,
                    extra_headers=replay_headers,
                )
            raise ProblemDetailError(
                status_code=409,
                title="Request in progress",
                detail="A request with this Idempotency-Key is currently in progress.",
                error_type="https://teamflow.dev/problems/idempotency-in-progress",
            ) from exc
        return result
    finally:
        await redis.delete(lock_key)
