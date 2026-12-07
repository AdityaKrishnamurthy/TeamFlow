import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.request_id import get_request_id, resolve_or_generate_request_id

logger = logging.getLogger("teamflow.errors")


class ProblemDetailError(Exception):
    """Domain or HTTP error serialized as RFC 7807 application/problem+json."""

    def __init__(
        self,
        *,
        status_code: int,
        title: str,
        detail: str,
        error_type: str = "about:blank",
        headers: dict[str, str] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.title = title
        self.detail = detail
        self.error_type = error_type
        self.headers = headers
        self.extra = extra


def _resolve_request_id(request: Request) -> str:
    state_id: str | None = getattr(request.state, "request_id", None)
    if state_id:
        return state_id
    ctx_id = get_request_id()
    if ctx_id:
        return ctx_id
    return resolve_or_generate_request_id(request.headers.get("x-request-id"))


def _problem_response(
    *,
    request: Request,
    status_code: int,
    title: str,
    detail: str,
    error_type: str = "about:blank",
    headers: dict[str, str] | None = None,
    extra: dict[str, Any] | None = None,
) -> JSONResponse:
    request_id = _resolve_request_id(request)
    body: dict[str, Any] = {
        "type": error_type,
        "title": title,
        "status": status_code,
        "detail": detail,
        "instance": str(request.url.path),
        "request_id": request_id,
    }
    if extra:
        body.update(extra)

    response_headers = dict(headers) if headers else {}
    response_headers.setdefault("X-Request-ID", request_id)
    return JSONResponse(
        status_code=status_code,
        content=body,
        media_type="application/problem+json",
        headers=response_headers,
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach RFC 7807 problem+json exception handlers to the FastAPI app."""

    @app.exception_handler(ProblemDetailError)
    async def handle_problem_detail(request: Request, exc: ProblemDetailError) -> JSONResponse:
        return _problem_response(
            request=request,
            status_code=exc.status_code,
            title=exc.title,
            detail=exc.detail,
            error_type=exc.error_type,
            headers=exc.headers,
            extra=exc.extra,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else "Request failed"
        return _problem_response(
            request=request,
            status_code=exc.status_code,
            title=detail,
            detail=detail,
            headers=dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = [
            {
                "loc": list(err.get("loc", ())),
                "msg": err.get("msg", "Invalid value"),
                "type": err.get("type", "value_error"),
            }
            for err in exc.errors()
        ]
        return _problem_response(
            request=request,
            status_code=422,
            title="Validation error",
            detail="One or more request fields failed validation.",
            error_type="https://teamflow.dev/problems/validation-error",
            extra={"errors": errors},
        )

    @app.exception_handler(Exception)
    async def handle_unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
        request_id = _resolve_request_id(request)
        logger.exception(
            "Unhandled server error on %s %s (request_id=%s)",
            request.method,
            request.url.path,
            request_id,
            exc_info=exc,
        )
        return _problem_response(
            request=request,
            status_code=500,
            title="Internal server error",
            detail="An unexpected error occurred.",
            error_type="https://teamflow.dev/problems/internal-error",
        )
