import inspect
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging import resolve_route_template
from app.db.session import get_db, get_session_factory
from app.models.enums import OutboxStatus
from app.models.outbox import OutboxEvent
from app.realtime import RealtimeManager

HTTP_REQUESTS_TOTAL = Counter(
    "teamflow_http_requests_total",
    "Total HTTP requests handled by TeamFlow API",
    ["method", "route", "status"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "teamflow_http_request_duration_seconds",
    "HTTP request duration in seconds",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

OUTBOX_BACKLOG_GAUGE = Gauge(
    "teamflow_outbox_backlog",
    "Number of pending outbox events waiting for relay",
)

ACTIVE_WEBSOCKETS_GAUGE = Gauge(
    "teamflow_websocket_connections_active",
    "Current number of open project WebSocket connections on this instance",
)


class MetricsMiddleware:
    """Pure ASGI middleware recording Prometheus request counts and duration histograms."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path") == "/metrics":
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
            duration = max(0.0, time.perf_counter() - start)
            method = str(scope.get("method", "GET")).upper()
            route = resolve_route_template(scope)
            HTTP_REQUESTS_TOTAL.labels(method=method, route=route, status=str(status_code)).inc()
            HTTP_REQUEST_DURATION_SECONDS.labels(method=method, route=route).observe(duration)


@asynccontextmanager
async def _open_metrics_db(app: FastAPI) -> AsyncGenerator[AsyncSession, None]:
    override = app.dependency_overrides.get(get_db)
    if override is not None:
        result = override()
        if inspect.isasyncgen(result):
            db = await anext(result)
            try:
                yield db
            finally:
                await result.aclose()
            return

    factory = get_session_factory()
    async with factory() as db:
        yield db


def register_metrics_route(app: FastAPI) -> None:
    """Register the Prometheus /metrics scrape endpoint on the FastAPI app."""

    @app.get("/metrics", include_in_schema=False, tags=["system"])
    async def prometheus_metrics() -> Response:
        pending_count = 0
        async with _open_metrics_db(app) as db:
            pending_count = int(
                (
                    await db.execute(
                        select(func.count())
                        .select_from(OutboxEvent)
                        .where(OutboxEvent.status == OutboxStatus.PENDING)
                    )
                ).scalar_one()
            )
        OUTBOX_BACKLOG_GAUGE.set(pending_count)

        manager: RealtimeManager | None = getattr(app.state, "realtime", None)
        ACTIVE_WEBSOCKETS_GAUGE.set(manager.connection_count() if manager is not None else 0)

        payload: Any = generate_latest()
        return Response(content=payload, media_type=CONTENT_TYPE_LATEST)
