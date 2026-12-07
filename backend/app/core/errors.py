from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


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
    body: dict[str, Any] = {
        "type": error_type,
        "title": title,
        "status": status_code,
        "detail": detail,
        "instance": str(request.url.path),
    }
    if extra:
        body.update(extra)
    return JSONResponse(
        status_code=status_code,
        content=body,
        media_type="application/problem+json",
        headers=headers,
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

    @app.exception_handler(HTTPException)
    async def handle_http_exception(request: Request, exc: HTTPException) -> JSONResponse:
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
