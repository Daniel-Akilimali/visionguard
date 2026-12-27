"""Application factory."""
from __future__ import annotations

import asyncio
import contextlib
import hmac
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import OperationalError, TimeoutError as PoolTimeout
from starlette.concurrency import run_in_threadpool

from . import __version__
from .config import get_settings
from .db import SessionLocal
from .realtime import ws
from .realtime.bus import bus
from .realtime.hub import hub
from .routers import auth, devices, events, organisation, profiles, sessions
from .services import sessions as svc

log = logging.getLogger("visionguard")
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: http://127.0.0.1:8765; "
       "connect-src 'self' ws: wss:; font-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")


def _maintain() -> list[tuple[str, dict]]:
    with SessionLocal() as db:
        rows = svc.mark_interrupted(db, set(hub.devices))
        messages = [(s.org_id, {"type": "session", "session": svc.session_out(s, svc.counts_for(db, [s.id])[s.id]).model_dump(mode="json")})
                    for s in rows]
        svc.apply_retention(db)
        return messages


async def _announce_loop() -> None:
    while True:
        hub.announce_watching()
        await asyncio.sleep(15)


async def _maintenance_loop() -> None:
    while True:
        await asyncio.sleep(get_settings().maintenance_interval_s)
        try:
            for org_id, message in await run_in_threadpool(_maintain):
                hub.publish(org_id, message)
        except Exception:  # noqa: BLE001 - e.g. database outage; try again next time
            log.exception("maintenance failed")


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI):
    hub.loop = asyncio.get_running_loop()
    tasks = [asyncio.create_task(_maintenance_loop())]
    if get_settings().cluster:
        bus.start(hub.on_bus, hub.on_bus_gap)
        tasks.append(asyncio.create_task(_announce_loop()))
    yield
    for t in tasks:
        t.cancel()
    bus.stop()
    hub.loop = None


def create_app() -> FastAPI:
    s = get_settings()
    logging.basicConfig(level=s.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = FastAPI(title="VisionGuard API", version=__version__, lifespan=lifespan,
                  docs_url=None if s.production else "/api/docs", redoc_url=None,
                  openapi_url=None if s.production else "/api/openapi.json")
    app.add_middleware(CORSMiddleware, allow_origins=s.allowed_origins, allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Authorization", "Content-Type"])
    if s.allowed_hosts != ["*"]:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=[*s.allowed_hosts, "localhost", "127.0.0.1"])

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        h = response.headers
        h["X-Content-Type-Options"], h["Referrer-Policy"], h["X-Frame-Options"] = "nosniff", "no-referrer", "DENY"
        h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if s.production:
            h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.url.path.startswith("/api/"):
            h.setdefault("Cache-Control", "no-store")
        if not request.url.path.startswith("/api/docs"):
            h["Content-Security-Policy"] = CSP
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError):
        first = exc.errors()[0]
        field = ".".join(str(p) for p in first["loc"][1:])
        # Input values are not echoed: they can contain passwords.
        return JSONResponse({"detail": f"{field}: {first['msg']}" if field else first["msg"],
                             "errors": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]}, 422)

    @app.exception_handler(OperationalError)
    @app.exception_handler(PoolTimeout)
    async def database_down(_: Request, exc: Exception):
        log.error("database unavailable: %s", exc.__class__.__name__)
        return JSONResponse({"detail": "The service is temporarily unavailable. Try again shortly"}, 503, {"Retry-After": "5"})

    @app.get("/healthz", tags=["health"])
    async def healthz():
        return {"status": "ok", "version": __version__}

    @app.get("/readyz", tags=["health"])
    def readyz():
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        return {"status": "ready", "devices_online": len(hub.devices)}

    @app.get("/api/internal/maintenance", include_in_schema=False)
    def maintenance(request: Request):
        """For hosts that pause idle instances: a daily call keeps retention running."""
        secret = s.cron_secret
        if not secret or not hmac.compare_digest(request.headers.get("authorization", "").encode(), f"Bearer {secret}".encode()):
            return JSONResponse({"detail": "Not found"}, 404)
        return {"interrupted": len(_maintain())}

    for r in (auth, organisation, devices, profiles, sessions, events):
        app.include_router(r.router)
    app.include_router(ws.router)

    if s.static_dir:
        root = Path(s.static_dir).resolve()
        app.mount("/assets", StaticFiles(directory=root / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith(("api/", "ws/")):
                return JSONResponse({"detail": "Not found"}, 404)
            candidate = (root / path).resolve()
            inside = candidate.is_relative_to(root) and candidate.is_file()
            return FileResponse(candidate if inside else root / "index.html")
    return app


app = create_app()
