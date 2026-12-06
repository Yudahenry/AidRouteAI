import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import db
from .config import Settings, get_settings
from .errors import AppError
from .logging import hash_session, request_id_var, setup_logging
from .routes import admin, clusters, dispatch, health, reports, state

log = logging.getLogger("aidroute.http")


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": message, "request_id": request_id_var.get()}},
        status_code=status,
        headers={"X-Request-ID": request_id_var.get()},
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    setup_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        db.run_migrations(settings.database_url, settings.migrations_dir)
        db.open_pool(settings.database_url)
        yield
        db.close_pool()

    app = FastAPI(title="AidRoute AI", version="0.1.0", lifespan=lifespan)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = uuid.uuid4().hex
        token = request_id_var.set(rid)
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
        except Exception:  # answered here, inside CORSMiddleware, so the browser can read the 500
            log.exception("unhandled error")
            response = _error(500, "INTERNAL_ERROR", "Unexpected server error.")
        try:
            status = response.status_code
            response.headers["X-Request-ID"] = rid
            return response
        finally:
            log.info(
                "request",
                extra={"fields": {
                    "route": request.url.path,
                    "method": request.method,
                    "status": status,
                    "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                    "session": hash_session(request.headers.get("x-session-id")),
                }},
            )
            request_id_var.reset(token)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Session-ID", "Idempotency-Key"],
        expose_headers=["X-Request-ID"],
    )

    @app.exception_handler(AppError)
    async def app_error(_: Request, exc: AppError):
        return _error(exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        first = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(p) for p in first.get("loc", []))
        return _error(422, "VALIDATION_ERROR", f"{where}: {first.get('msg', 'invalid input')}")

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException):
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "HTTP_ERROR")
        return _error(exc.status_code, code, str(exc.detail))

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception):
        log.exception("unhandled error")
        return _error(500, "INTERNAL_ERROR", "Unexpected server error.")

    app.include_router(health.router)
    app.include_router(state.router)
    app.include_router(admin.router)
    app.include_router(reports.router)
    app.include_router(clusters.router)
    app.include_router(dispatch.router)
    return app

