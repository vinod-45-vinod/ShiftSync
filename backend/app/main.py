from contextlib import asynccontextmanager
from pathlib import Path
from time import monotonic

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
from app.workforce_api import BROWSER_HEADER, workforce_router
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
    auth_limits = {"register": 8, "login": 40, "invitation": 30}
    auth_attempts: dict[tuple[str, str], int] = {}
    auth_window = 0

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
        nonlocal auth_window
        path = request.url.path.rstrip("/")
        action = path.removeprefix("/api/workforce/auth/")
        if request.method == "POST" and action in auth_limits:
            window = int(monotonic() // 60)
            if window != auth_window:
                auth_attempts.clear()
                auth_window = window
            key = (action, request.client.host if request.client else "")
            attempts = auth_attempts.get(key, 0)
            if attempts >= auth_limits[action] or (key not in auth_attempts and len(auth_attempts) >= 4096):
                return JSONResponse(
                    {"detail": "Too many attempts. Try again in a minute."},
                    status_code=429, headers={"Retry-After": "60", "Cache-Control": "no-store"},
                )
            auth_attempts[key] = attempts + 1
        if path == "/mcp":
            origin = request.headers.get("origin")
            if origin is not None and origin not in settings.mcp_allowed_origins:
                return JSONResponse({"detail": "Untrusted MCP origin."}, status_code=403)
        return await call_next(request)

    if settings.frontend_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.frontend_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "DELETE"],
            allow_headers=["Authorization", "Content-Type", BROWSER_HEADER],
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
    mcp_url = f"https://{settings.render_external_hostname}/mcp" if settings.render_external_hostname else ""
    app.include_router(workforce_router(sessions, mcp_url, cross_site=bool(settings.frontend_origins)))

    frontend = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    index = frontend / "index.html"
    if index.is_file():
        app.mount("/assets", StaticFiles(directory=frontend / "assets"), name="assets")

        @app.get("/", include_in_schema=False)
        def employee_directory():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})

    app.mount("/", mcp_app)
    return app
