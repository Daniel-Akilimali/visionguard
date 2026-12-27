"""Local console API. Bound to loopback, and useless to other web pages or local users without its key."""
from __future__ import annotations

import asyncio
import contextlib
import hmac
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..cloud.client import PairingError
from ..controller import AgentController, ControllerError

STATIC = Path(__file__).parent / "static"
COOKIE = "vg_local"


class StartBody(BaseModel):
    consent: bool
    title: str = Field("", max_length=200)
    subject_label: str = Field("", max_length=200)


class PairBody(BaseModel):
    url: str = Field(max_length=300)
    code: str = Field(min_length=4, max_length=20)
    name: str | None = Field(None, max_length=120)


class CameraBody(BaseModel):
    index: int = Field(ge=0, le=64)


class AnswerBody(BaseModel):
    accept: bool


def create_app(controller: AgentController, key: str, port: int) -> FastAPI:
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    origins = {f"http://{h}" for h in hosts}

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI):
        loop = asyncio.get_running_loop()

        def on_error(loop_, context):
            # Windows raises this whenever a browser tab closes mid-stream; it is not a fault.
            if not isinstance(context.get("exception"), ConnectionResetError):
                loop_.default_exception_handler(context)
        loop.set_exception_handler(on_error)
        task = asyncio.create_task(controller.run())
        yield
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await asyncio.to_thread(controller.shutdown)

    app = FastAPI(title="VisionGuard local console", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    def has_key(value: str | None) -> bool:
        return value is not None and hmac.compare_digest(value.encode(), key.encode())

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # A fixed Host list defeats DNS rebinding; the Origin check defeats cross-site requests.
        if request.headers.get("host") not in hosts:
            return JSONResponse({"detail": "Unknown host"}, 421)
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD") and origin not in origins:
            return JSONResponse({"detail": "Cross-origin request refused"}, 403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; frame-ancestors 'none'")
        return response

    def authorised(request: Request) -> None:
        if not has_key(request.cookies.get(COOKIE)):
            raise HTTPException(401, "Open the console from the VisionGuard Agent application")

    @app.exception_handler(ControllerError)
    @app.exception_handler(PairingError)
    async def user_error(_: Request, exc: Exception):
        return JSONResponse({"detail": str(exc)}, 409)

    @app.get("/")
    def index(request: Request, key: str | None = None):
        if key is not None and has_key(key):
            response = RedirectResponse("/", 303)  # keeps the key out of the address bar and history
            response.set_cookie(COOKIE, key, httponly=True, samesite="strict")
            return response
        if not has_key(request.cookies.get(COOKIE)):
            return FileResponse(STATIC / "locked.html", 401)
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    secured = [Depends(authorised)]

    @app.get("/api/state", dependencies=secured)
    def state():
        return controller.state()

    @app.get("/api/cameras", dependencies=secured)
    def cameras():
        found = controller.cameras()
        chosen = controller.selected_camera(found)
        return {"cameras": [c.as_dict() for c in found], "selected": chosen.index if chosen else None}

    @app.post("/api/camera", dependencies=secured)
    def select_camera(body: CameraBody):
        controller.select_camera(body.index)
        return {"ok": True}

    @app.post("/api/preview/start", dependencies=secured)
    def preview_start():
        controller.start_preview()
        return {"ok": True}

    @app.post("/api/preview/stop", dependencies=secured)
    def preview_stop():
        controller.stop_preview()
        return {"ok": True}

    @app.post("/api/recalibrate", dependencies=secured)
    def recalibrate():
        if controller.pipeline:
            controller.pipeline.recalibrate()
        return {"ok": True}

    @app.post("/api/session/start", dependencies=secured)
    def session_start(body: StartBody):
        controller.start_session(consent=body.consent, title=body.title.strip(), subject_label=body.subject_label.strip())
        return {"ok": True}

    @app.post("/api/session/answer", dependencies=secured)
    def session_answer(body: AnswerBody):
        controller.answer_request(body.accept)
        return {"ok": True}

    @app.post("/api/session/stop", dependencies=secured)
    def session_stop():
        controller.stop_session("ended_by_participant")
        return {"ok": True}

    @app.get("/api/events", dependencies=secured)
    def events():
        session = controller.session
        return [e.model_dump(mode="json") for e in controller.store.session_events(session.id)] if session else []

    @app.post("/api/pair", dependencies=secured)
    async def pair(body: PairBody):
        if controller.session:
            raise ControllerError("End the monitoring session before pairing")
        return await controller.cloud.pair(body.url, body.code, body.name)

    @app.post("/api/unpair", dependencies=secured)
    async def unpair():
        if controller.session:
            raise ControllerError("End the monitoring session before unpairing")
        controller.request = None
        await controller.cloud.unpair()
        return {"ok": True}

    @app.get("/preview.mjpg")
    async def preview(request: Request, token: str | None = None):
        local = has_key(request.cookies.get(COOKIE))
        if not local and not controller.preview_allowed(token):
            raise HTTPException(403, "Preview not authorised")
        pipeline = controller.pipeline
        if pipeline is None:
            raise HTTPException(409, "The camera is off")

        async def frames():
            pipeline.add_viewer()
            last = pipeline.jpeg()[0]
            try:
                # A grant is checked when the stream opens; it then lasts until the session ends.
                while controller.pipeline is pipeline and (local or controller.session):
                    fid, data = pipeline.jpeg()
                    if fid != last:
                        last = fid
                        yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                               + str(len(data)).encode() + b"\r\n\r\n" + data + b"\r\n")
                    await asyncio.sleep(0.02)
            finally:
                pipeline.remove_viewer()

        return StreamingResponse(frames(), media_type="multipart/x-mixed-replace; boundary=frame",
                                 headers={"Cache-Control": "no-store", "Cross-Origin-Resource-Policy": "cross-origin"})

    @app.websocket("/ws/state")
    async def ws_state(ws: WebSocket):
        if (ws.headers.get("host") not in hosts or ws.headers.get("origin") not in origins
                or not has_key(ws.cookies.get(COOKIE))):
            await ws.close(4401)
            return
        await ws.accept()
        with contextlib.suppress(WebSocketDisconnect, RuntimeError):
            while True:
                await ws.send_json(await asyncio.to_thread(controller.state))
                await asyncio.sleep(0.2)

    return app
