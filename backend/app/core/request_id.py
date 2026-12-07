import contextvars
import re
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "teamflow_request_id",
    default=None,
)


def get_request_id() -> str | None:
    """Return the active request_id bound in the current async task, if any."""
    return _request_id_var.get()


def resolve_or_generate_request_id(raw_header: str | None) -> str:
    """Validate client-supplied X-Request-ID against safe ASCII chars or generate UUIDv4."""
    if raw_header:
        stripped = raw_header.strip()
        if _SAFE_REQUEST_ID_RE.match(stripped):
            return stripped
    return str(uuid.uuid4())


class RequestIDMiddleware:
    """Pure ASGI middleware that assigns X-Request-ID to scope.state and response headers."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return

        raw_header: str | None = None
        for key, value in scope.get("headers", ()):
            if key.lower() == b"x-request-id":
                raw_header = value.decode("latin-1")
                break

        request_id = resolve_or_generate_request_id(raw_header)
        state = scope.setdefault("state", {})
        state["request_id"] = request_id
        token = _request_id_var.set(request_id)

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", ()))
                if not any(k.lower() == b"x-request-id" for k, _ in headers):
                    headers.append((b"x-request-id", request_id.encode("ascii")))
                    message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            _request_id_var.reset(token)
