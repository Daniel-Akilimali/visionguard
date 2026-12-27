"""WebSocket endpoints for agents and dashboards."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from ..config import get_settings
from ..db import SessionLocal, utcnow
from ..deps import user_from_token
from ..models import Device, MonitoringSession
from ..security import read_token
from ..services import sessions as svc
from .hub import DashboardConn, DeviceConn, hub

log = logging.getLogger(__name__)
router = APIRouter()
MAX_MESSAGE = 512_000
DEVICE_SILENCE_S = 45  # heartbeats arrive every 10 s


class TooLarge(Exception):
    pass


async def _receive(ws: WebSocket, timeout: float) -> dict:
    raw = await asyncio.wait_for(ws.receive_text(), timeout)
    if len(raw) > MAX_MESSAGE:
        raise TooLarge
    msg = json.loads(raw)
    if not isinstance(msg, dict):
        raise ValueError("not an object")
    return msg


def _db(fn):
    """Run a database function on a worker thread with its own session."""
    def call():
        with SessionLocal() as db:
            return fn(db)
    return run_in_threadpool(call)


@router.websocket("/ws/agent")
async def agent_socket(ws: WebSocket):
    scheme, _, token = ws.headers.get("authorization", "").partition(" ")
    claims = read_token(token, "agent") if scheme.lower() == "bearer" else None

    def load(db):
        d = db.get(Device, claims["sub"])
        if d is None or d.revoked:
            return None
        d.last_seen_at = utcnow()
        message = svc.welcome(db, d)
        db.commit()
        return d.id, d.org_id, message

    found = await _db(load) if claims else None
    if not found:
        await ws.close(4401)
        return
    device_id, org_id, message = found
    await ws.accept()
    conn = DeviceConn(ws, org_id, device_id)
    await hub.attach_device(conn)
    await conn.send(message)
    expires, last_saved = float(claims["exp"]), 0.0
    try:
        while True:
            if time.time() > expires:
                await ws.close(4401)
                break
            msg = await _receive(ws, DEVICE_SILENCE_S)
            kind = msg.get("type")
            if kind == "batch":
                items = msg.get("items", [])[:200]

                def apply(db):
                    result = svc.ingest(db, device_id, org_id, items)
                    return *result, svc.pending_stops(db, device_id)
                acked, rejected, published, stops = await _db(apply)
                await conn.send({"type": "ack", "items": acked, "rejected": rejected})
                for m in published:
                    hub.publish(org_id, m)
                for sid in stops:
                    await conn.send({"type": "session.stop", "session_id": sid})
            elif kind == "telemetry" and isinstance(msg.get("data"), dict):
                if conn.session_id and msg["data"].get("session_id") == conn.session_id:
                    hub.publish_telemetry(conn, msg["data"])
            elif kind == "heartbeat":
                data = msg.get("data") or {}
                conn.health = {k: data.get(k) for k in ("agent_version", "camera_connected", "fps", "outbox")}
                await _track_session(conn, data.get("session_id"))
                if time.monotonic() - last_saved > 25:
                    last_saved = time.monotonic()
                    await _db(lambda db: _seen(db, device_id, data.get("agent_version")))
            elif kind == "auth":
                fresh = read_token(str(msg.get("access_token", "")), "agent")
                if fresh and fresh["sub"] == device_id:
                    expires = float(fresh["exp"])
    except (WebSocketDisconnect, TimeoutError, RuntimeError):
        pass
    except (ValueError, TooLarge):
        await hub._close(ws, 4400)
    except Exception:
        log.exception("agent connection failed")  # e.g. database outage: the agent keeps its queue and retries
        await hub._close(ws, 1011)
    finally:
        if hub.detach_device(conn):
            with contextlib.suppress(Exception):
                await _db(lambda db: _seen(db, device_id, None))


def _seen(db, device_id: str, version: str | None) -> None:
    if d := db.get(Device, device_id):
        d.last_seen_at = utcnow()
        if version:
            d.agent_version = str(version)[:20]
        db.commit()


async def _track_session(conn: DeviceConn, session_id: str | None) -> None:
    if session_id == conn.session_id:
        return

    def owned_active(db):
        if not session_id:
            return None, None
        resumed = svc.resume_if_reported(db, session_id, conn.device_id)
        s = db.get(MonitoringSession, session_id)
        ok = s is not None and s.device_id == conn.device_id
        out = svc.session_out(s, svc.counts_for(db, [s.id])[s.id]).model_dump(mode="json") if resumed else None
        return (session_id if ok else None), out
    conn.session_id, resumed = await _db(owned_active)
    if resumed:
        hub.publish(conn.org_id, {"type": "session", "session": resumed})
    await hub.sync_streaming()


@router.websocket("/ws/dashboard")
async def dashboard_socket(ws: WebSocket):
    origin = ws.headers.get("origin")
    same_origin = origin and origin.split("://", 1)[-1] == ws.headers.get("host")
    if origin and not same_origin and origin not in get_settings().allowed_origins:
        await ws.close(4403)
        return
    await ws.accept()

    async def authenticate(msg: dict) -> tuple[str, str, float] | None:
        token = str(msg.get("access_token", ""))
        user = await _db(lambda db: user_from_token(db, token))
        claims = read_token(token, "dashboard")
        return (user.id, user.org_id, float(claims["exp"])) if user and claims else None

    conn = writer = None
    try:
        # The token travels in the first message: URLs end up in logs.
        first = await _receive(ws, 10)
        who = await authenticate(first) if first.get("type") == "auth" else None
        if not who:
            await ws.close(4401)
            return
        conn, expires = DashboardConn(ws, who[1], who[0]), who[2]
        hub.dashboards.add(conn)
        await ws.send_json({"type": "ready"})

        async def pump():
            while True:
                await asyncio.wait_for(ws.send_json(await conn.queue.get()), 10)
        writer = asyncio.create_task(pump())
        while not writer.done():
            if time.time() > expires:
                await ws.close(4401)
                break
            msg = await _receive(ws, 60)  # clients ping every 20 s
            if msg.get("type") == "auth":
                renewed = await authenticate(msg)
                if not renewed or renewed[0] != conn.user_id:
                    await ws.close(4401)
                    break
                expires = renewed[2]
            elif msg.get("type") == "watch":
                conn.watching = msg.get("session_id")
                await hub.sync_streaming()
    except (WebSocketDisconnect, TimeoutError, RuntimeError):
        pass
    except (ValueError, TooLarge):
        await hub._close(ws, 4400)
    finally:
        if writer:
            writer.cancel()
        if conn:
            hub.dashboards.discard(conn)
            await hub.sync_streaming()
