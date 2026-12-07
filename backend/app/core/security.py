import json
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings, get_settings
from app.core.request_id import get_request_id

_BASE_SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
)


class _BodyTooLargeError(BaseException):
    """Internal control signal when streamed request body exceeds max bytes."""


class SecurityHeadersMiddleware:
    """Pure ASGI middleware adding protective HTTP security headers to every response."""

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
        include_hsts = settings.cookie_secure

        async def send_with_security_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", ()))
                existing = {k.lower() for k, _ in headers}
                for key, value in _BASE_SECURITY_HEADERS:
                    if key not in existing:
                        headers.append((key, value))
                if include_hsts and b"strict-transport-security" not in existing:
                    headers.append(
                        (
                            b"strict-transport-security",
                            b"max-age=31536000; includeSubDomains",
                        )
                    )
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_security_headers)


class BodySizeLimitMiddleware:
    """Pure ASGI middleware capping incoming request bodies via Content-Length and stream count."""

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
        max_bytes = settings.max_request_body_bytes
        path = str(scope.get("path", ""))

        for key, value in scope.get("headers", ()):
            if key.lower() == b"content-length":
                try:
                    declared = int(value.decode("ascii"))
                except ValueError:
                    break
                if declared > max_bytes:
                    await _send_payload_too_large(scope, send, path=path, max_bytes=max_bytes)
                    return

        received_bytes = 0
        response_started = False

        async def bounded_receive() -> Message:
            nonlocal received_bytes
            message = await receive()
            if message["type"] == "http.request":
                chunk = message.get("body", b"")
                received_bytes += len(chunk)
                if received_bytes > max_bytes:
                    raise _BodyTooLargeError
            return message

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, bounded_receive, tracked_send)
        except _BodyTooLargeError:
            if not response_started:
                await _send_payload_too_large(scope, send, path=path, max_bytes=max_bytes)


async def _send_payload_too_large(
    scope: Scope,
    send: Send,
    *,
    path: str,
    max_bytes: int,
) -> None:
    state = scope.get("state", {})
    request_id = str(state.get("request_id") or get_request_id() or uuid.uuid4())
    payload = json.dumps(
        {
            "type": "https://teamflow.dev/problems/payload-too-large",
            "title": "Payload too large",
            "status": 413,
            "detail": f"Request body exceeds maximum allowed size of {max_bytes} bytes.",
            "instance": path,
            "request_id": request_id,
        }
    ).encode("utf-8")
    headers = [
        (b"content-type", b"application/problem+json"),
        (b"content-length", str(len(payload)).encode("ascii")),
        (b"x-request-id", request_id.encode("ascii")),
    ]
    await send({"type": "http.response.start", "status": 413, "headers": headers})
    await send({"type": "http.response.body", "body": payload})
