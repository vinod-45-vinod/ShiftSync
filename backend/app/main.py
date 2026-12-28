from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.api import api_router
from app.config import Settings
from app.employees import EmployeeService
from app.mcp_server import employee_mcp
from app.workforce_api import workforce_router
from app.workforce_auth import DomainError


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys = ON")

    sessions = sessionmaker(engine)
    service = EmployeeService(sessions)
    mcp_app = employee_mcp(settings, EmployeeService(sessions, settings.mcp_restaurant_id))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            async with mcp_app.lifespan(app):
                yield
        finally:
            engine.dispose()

    app = FastAPI(title="ShiftSync", lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, exc: RequestValidationError):
        return JSONResponse({"detail": [
            {field: error[field] for field in ("loc", "msg", "type")}
            for error in exc.errors()
        ]}, status_code=422)

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError):
        headers = {"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else None
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=headers)

    @app.middleware("http")
    async def validate_mcp_origin(request: Request, call_next):
        if request.url.path.rstrip("/") == "/mcp":
            origin = request.headers.get("origin")
            if origin is not None and origin not in settings.mcp_allowed_origins:
                return JSONResponse({"detail": "Untrusted MCP origin."}, status_code=403)
        return await call_next(request)

    if settings.frontend_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.frontend_origins,
            allow_methods=["GET", "POST", "PUT", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
        )
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=[
            "localhost", "127.0.0.1", *settings.public_hosts,
            *([settings.render_external_hostname] if settings.render_external_hostname else []),
        ],
        www_redirect=False,
    )
    app.include_router(api_router(settings, service, engine))
    app.include_router(workforce_router(sessions))

    frontend = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    index = frontend / "index.html"
    if index.is_file():
        app.mount("/assets", StaticFiles(directory=frontend / "assets"), name="assets")

        @app.get("/", include_in_schema=False)
        def employee_directory():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})

    app.mount("/", mcp_app)
    return app
