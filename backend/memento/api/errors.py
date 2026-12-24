"""One JSON shape for every error: ``{"error": {"code", "message"}}``."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from ..util import MementoError

log = logging.getLogger("memento.api")


def error(status: int, code: str, message: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status, headers)


def install(app: FastAPI) -> None:
    @app.exception_handler(MementoError)
    def known(_: Request, exc: MementoError) -> JSONResponse:
        return error(exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    def invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {"loc": (), "msg": "invalid"}
        field = ".".join(str(p) for p in first["loc"][1:])
        return error(
            422,
            "invalid_request",
            f"Invalid value for {field}: {first['msg']}" if field else "Invalid request.",
        )

    @app.exception_handler(HTTPException)
    def http(_: Request, exc: HTTPException) -> JSONResponse:
        return error(exc.status_code, "http_error", str(exc.detail), dict(exc.headers or {}))

    @app.exception_handler(Exception)
    def unexpected(request: Request, exc: Exception) -> JSONResponse:
        # Details go to the log only; responses must not leak paths or internals.
        log.error("Unhandled error in %s %s", request.method, request.url.path, exc_info=exc)
        return error(500, "internal_error", "Something went wrong. Please try again.")
