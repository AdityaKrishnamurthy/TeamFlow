from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.api.activity import router as activity_router
from app.api.admin import router as admin_router
from app.api.comments import comments_router, task_comments_router
from app.api.invitations import public_router as public_invitations_router
from app.api.invitations import router as project_invitations_router
from app.api.projects import router as projects_router
from app.api.tasks import router as tasks_router
from app.api.ws import router as ws_router
from app.auth.router import router as auth_router
from app.auth.router import users_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import RequestLoggingMiddleware, configure_logging
from app.core.metrics import MetricsMiddleware, register_metrics_route
from app.core.rate_limiter import RateLimitMiddleware
from app.core.request_id import RequestIDMiddleware
from app.core.security import BodySizeLimitMiddleware, SecurityHeadersMiddleware
from app.db.redis import create_redis_client
from app.db.session import create_engine, create_session_factory
from app.realtime import RealtimeManager
from app.services.inprocess_relay import InProcessOutboxRelay
from app.services.outbox_handlers import build_outbox_handlers


class HealthResponse(BaseModel):
    """Response schema for the health check endpoint."""

    status: str
    version: str


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        redis_client = create_redis_client(resolved_settings.redis_url)
        realtime_manager = RealtimeManager()
        app.state.redis = redis_client
        app.state.realtime = realtime_manager
        relay: InProcessOutboxRelay | None = None
        relay_engine = None
        if resolved_settings.outbox_relay_in_process:
            relay_engine = create_engine(resolved_settings.database_url)
            relay = InProcessOutboxRelay(
                create_session_factory(relay_engine),
                handlers=build_outbox_handlers(resolved_settings),
                redis=redis_client,
                sweep_seconds=resolved_settings.outbox_sweep_seconds,
            )
            relay.start()
        try:
            yield
        finally:
            if relay is not None:
                await relay.stop()
            if relay_engine is not None:
                await relay_engine.dispose()
            await realtime_manager.shutdown()
            await redis_client.aclose()

    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        lifespan=lifespan,
    )
    configure_logging()
    application.state.settings = resolved_settings
    application.state.realtime = RealtimeManager()
    register_exception_handlers(application)
    allowed_origins = [
        origin.strip() for origin in resolved_settings.frontend_url.split(",") if origin.strip()
    ]
    # Execution order outer->inner:
    # RequestID -> Logging -> CORS -> SecurityHeaders -> BodyLimit -> RateLimit -> Metrics.
    application.add_middleware(MetricsMiddleware)
    application.add_middleware(RateLimitMiddleware)
    application.add_middleware(BodySizeLimitMiddleware)
    application.add_middleware(SecurityHeadersMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "If-Match",
            "X-Request-ID",
        ],
        expose_headers=[
            "ETag",
            "X-Request-ID",
            "RateLimit-Limit",
            "RateLimit-Remaining",
            "RateLimit-Reset",
            "Retry-After",
            "Idempotency-Replayed",
        ],
    )
    application.add_middleware(RequestLoggingMiddleware)
    application.add_middleware(RequestIDMiddleware)

    application.include_router(auth_router)
    application.include_router(users_router)
    application.include_router(projects_router)
    application.include_router(project_invitations_router)
    application.include_router(public_invitations_router)
    application.include_router(tasks_router)
    application.include_router(task_comments_router)
    application.include_router(comments_router)
    application.include_router(activity_router)
    application.include_router(admin_router)
    application.include_router(ws_router)
    register_metrics_route(application)

    @application.get("/health", response_model=HealthResponse, tags=["system"])
    async def health() -> HealthResponse:
        return HealthResponse(status="ok", version=resolved_settings.app_version)

    return application


app = create_app()
