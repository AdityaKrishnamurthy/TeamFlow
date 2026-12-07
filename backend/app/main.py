from fastapi import FastAPI
from pydantic import BaseModel

from app.auth.router import router as auth_router
from app.auth.router import users_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers


class HealthResponse(BaseModel):
    """Response schema for the health check endpoint."""

    status: str
    version: str


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()
    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
    )
    application.state.settings = resolved_settings
    register_exception_handlers(application)

    application.include_router(auth_router)
    application.include_router(users_router)

    @application.get("/health", response_model=HealthResponse, tags=["system"])
    async def health() -> HealthResponse:
        return HealthResponse(status="ok", version=resolved_settings.app_version)

    return application


app = create_app()
