"""FastAPI app factory. The ASGI app object lives in app/asgi.py (uvicorn app.asgi:app --workers 1)."""
from __future__ import annotations

import asyncio
import contextlib
import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from . import app_settings
from .auth import bootstrap_admin
from .config import BACKEND_DIR, Settings, get_settings
from .context import AppContext
from .db import Base, Database
from .errors import ApiError, api_error_handler, validation_error_handler
from .hub import Hub
from .ratelimit import RateLimiter
from .routers import admin, device, kiosk, ws
from .services.game import Game

log = logging.getLogger("app")


def run_migrations(database_url: str) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")


def init_database(ctx: AppContext, create_schema: bool = False) -> None:
    """Schema (Alembic, or create_all for tests), default settings, first admin, crash recovery."""
    if create_schema:
        Base.metadata.create_all(ctx.db.engine)
    elif ctx.config.auto_migrate:
        run_migrations(ctx.config.database_url)
    with ctx.db.session() as s:
        app_settings.ensure_defaults(s)
        if bootstrap_admin(s, ctx.config.admin_email, ctx.config.admin_password):
            log.info("created first admin user %s", ctx.config.admin_email)
    ctx.game.recover_on_startup()


class SecurityHeaders:
    """Pure ASGI middleware (safe for long-polls and websockets)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def _send(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers += [
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"no-referrer"),
                ]
                if scope["path"].startswith("/api/"):
                    headers.append((b"cache-control", b"no-store"))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, _send)


def create_app(settings: Settings | None = None, *, create_schema: bool = False) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=settings.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not settings.device_key:
        log.warning("DEVICE_KEY is not set - every device request will be rejected")

    db = Database(settings.database_url)
    hub = Hub(online_window_s=settings.device_online_s)
    game = Game(settings, db, hub)
    ctx = AppContext(config=settings, db=db, hub=hub, game=game, limiter=RateLimiter(),
                     jwt_secret=settings.resolved_jwt_secret())

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        if not getattr(app.state, "initialised", False):
            init_database(ctx, create_schema=create_schema)
            app.state.initialised = True
        task = asyncio.create_task(game.monitor_loop())
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            db.engine.dispose()

    app = FastAPI(
        title="Driver Behaviour Test",
        lifespan=lifespan,
        exception_handlers={ApiError: api_error_handler, RequestValidationError: validation_error_handler},
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    app.state.ctx = ctx
    app.add_middleware(SecurityHeaders)
    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "X-Device-Key"],
        )

    app.include_router(kiosk.router)
    app.include_router(device.router)
    app.include_router(admin.router)
    app.include_router(ws.router)

    @app.get("/api/health", tags=["meta"])
    def health():
        return {"ok": True, "device_online": hub.is_online(settings.track_device_id)}

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    def api_not_found(rest: str):
        return JSONResponse({"code": "NOT_FOUND", "message": "Not found."}, status_code=404)

    dist = Path(settings.frontend_dist)
    index = dist / "index.html"

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        """Serve the built frontend: '/' = kiosk, '/admin/*' = admin (client-side routing)."""
        if not index.exists():
            return JSONResponse(
                {"message": "Frontend not built. Run `npm run build` in frontend/ (or use the Vite dev server)."},
                status_code=404,
            )
        if full_path:
            candidate = (dist / full_path).resolve()
            if candidate.is_file() and dist.resolve() in candidate.parents:
                return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return app

