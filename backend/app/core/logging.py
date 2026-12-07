import logging
import sys
import time
from typing import Any

import structlog
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.request_id import get_request_id

_CONFIGURED = False


def configure_logging(*, level: int = logging.INFO) -> None:
    """Configure structlog to emit single-line JSON events through stdlib logging."""
    global _CONFIGURED
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )

    access_logger = logging.getLogger("teamflow.access")
    access_logger.disabled = False
    access_logger.propagate = True
    access_logger.setLevel(level)
    if not _CONFIGURED and not access_logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(message)s"))
        access_logger.addHandler(handler)
    _CONFIGURED = True


def resolve_route_template(scope: Scope) -> str:
    """Return the OpenAPI route template path or 'unmatched' to bound cardinality."""
    route = scope.get("route")
    path_template: str | None = getattr(route, "path", None)
    if path_template:
        return path_template
    return "unmatched"


class RequestLoggingMiddleware:
    """Pure ASGI middleware logging HTTP method, route template, status, duration, and user ID."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._logger = structlog.get_logger("teamflow.access")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()
        status_code = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
            state: dict[str, Any] = scope.get("state", {})
            request_id = state.get("request_id") or get_request_id()
            user_id = state.get("user_id")
            self._logger.info(
                "http_request",
                method=scope.get("method", ""),
                route=resolve_route_template(scope),
                status=status_code,
                duration_ms=duration_ms,
                user_id=str(user_id) if user_id is not None else None,
                request_id=request_id,
            )
