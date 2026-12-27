"""Registry of live device and dashboard connections. In cluster mode `bus` links the registries of all instances."""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import timedelta

from fastapi import WebSocket
from sqlalchemy import select

from ..config import get_settings
from ..db import SessionLocal, utcnow
from ..models import Device
from .bus import bus

log = logging.getLogger(__name__)
PRESENCE_S = 30  # heartbeats renew a device's shared presence every 10 s
ROTATE = 1001    # "going away": reconnect at once


@dataclass(eq=False)
class DashboardConn:
    ws: WebSocket
    org_id: str
    user_id: str
    watching: str | None = None  # session id whose telemetry this viewer wants
    # Telemetry may be dropped for a slow viewer; events may not.
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=500))


@dataclass(eq=False)
class DeviceConn:
    ws: WebSocket
    org_id: str
    device_id: str
    health: dict = field(default_factory=dict)
    session_id: str | None = None
    streaming: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))

    async def send(self, message: dict) -> bool:
        try:
            async with self.lock:
                await asyncio.wait_for(self.ws.send_json(message), 5)
            return True
        except Exception:  # noqa: BLE001 - the reader loop handles the disconnect
            return False


class Hub:
    def __init__(self) -> None:
        self.devices: dict[str, DeviceConn] = {}
        self.dashboards: set[DashboardConn] = set()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.remote_watch: dict[str, tuple[float, set[tuple[str, str]]]] = {}  # instance -> (when, {(org, session)})

    # other instances
    def on_bus(self, sender: str, m: dict) -> None:
        op = m.get("op")
        if op == "publish":
            self._deliver(m["org"], m["message"])
        elif op == "telemetry":
            self._deliver_telemetry(m["org"], m["session"], m["data"])
        elif op == "command" and m["device"] in self.devices:
            asyncio.ensure_future(self._remote_command(m))
        elif op == "kick_device" and m["device"] in self.devices:
            asyncio.ensure_future(self._close(self.devices[m["device"]].ws, 4403))
        elif op == "kick_user":
            asyncio.ensure_future(self._kick_user(m["user"]))
        elif op == "watch":
            self.remote_watch[sender] = (time.monotonic(), {tuple(p) for p in m["pairs"]})
            asyncio.ensure_future(self._apply_streaming())

    async def _remote_command(self, m: dict) -> None:
        ok = await self.send_device(m["device"], m["message"])
        if m.get("ack"):
            await bus.confirm(m["ack"], ok)

    def on_bus_gap(self) -> None:
        """Messages may have been missed: reconnecting makes every client fetch the current state."""
        for c in [*self.devices.values(), *self.dashboards]:
            asyncio.ensure_future(self._close(c.ws, ROTATE))

    def announce_watching(self) -> None:
        bus.post({"op": "watch", "pairs": list({(c.org_id, c.watching) for c in self.dashboards if c.watching})})

    def _watched(self, org_id: str, session_id: str | None, remote_only: bool = False) -> bool:
        if session_id is None:
            return False
        if not remote_only and any(c.watching == session_id and c.org_id == org_id for c in self.dashboards):
            return True
        cutoff = time.monotonic() - 40
        self.remote_watch = {k: v for k, v in self.remote_watch.items() if v[0] > cutoff}
        return any((org_id, session_id) in pairs for _, pairs in self.remote_watch.values())

    # devices
    def online(self, device: Device) -> bool:
        if device.id in self.devices:
            return True
        return bool(get_settings().cluster and device.conn_id and device.conn_seen_at
                    and utcnow() - device.conn_seen_at < timedelta(seconds=PRESENCE_S))

    def health(self, device: Device) -> dict | None:
        if conn := self.devices.get(device.id):
            return conn.health
        return device.conn_health if self.online(device) else None

    async def attach_device(self, conn: DeviceConn) -> None:
        old = self.devices.get(conn.device_id)
        self.devices[conn.device_id] = conn
        if old:
            await self._close(old.ws, 4409)  # the newest connection wins
        self.publish(conn.org_id, {"type": "device", "device_id": conn.device_id, "online": True})

    def detach_device(self, conn: DeviceConn, announce: bool = True) -> bool:
        if self.devices.get(conn.device_id) is not conn:
            return False
        del self.devices[conn.device_id]
        if announce:
            self.announce_offline(conn)
        return True

    def announce_offline(self, conn: DeviceConn) -> None:
        self.publish(conn.org_id, {"type": "device", "device_id": conn.device_id, "online": False})

    def kick_device(self, device_id: str) -> None:
        """Worker threads, like `kick_user`, `push` and `command`."""
        if conn := self.devices.get(device_id):
            self.run(self._close(conn.ws, 4403))
        bus.send_now({"op": "kick_device", "device": device_id})

    def kick_user(self, user_id: str) -> None:
        self.run(self._kick_user(user_id))
        bus.send_now({"op": "kick_user", "user": user_id})

    async def _kick_user(self, user_id: str) -> None:
        for c in [c for c in self.dashboards if c.user_id == user_id]:
            await self._close(c.ws, 4401)

    @staticmethod
    async def _close(ws: WebSocket, code: int) -> None:
        try:
            await asyncio.wait_for(ws.close(code), 5)
        except Exception:  # noqa: BLE001 - already gone
            pass

    async def send_device(self, device_id: str, message: dict) -> bool:
        conn = self.devices.get(device_id)
        return bool(conn) and await conn.send(message)

    def push(self, device_id: str, message: dict) -> None:
        """Deliver if connected, without waiting."""
        if device_id in self.devices:
            self.run(self.send_device(device_id, message))
        else:
            bus.send_now({"op": "command", "device": device_id, "message": message})

    def command(self, device_id: str, message: dict) -> bool:
        """Deliver to the device and wait for the write."""
        if not self.loop:
            return False
        if device_id not in self.devices:
            if not bus.enabled:
                return False
            with SessionLocal() as db:
                device = db.scalar(select(Device).where(Device.id == device_id))
                reachable = device is not None and self.online(device)
            return reachable and bus.request({"op": "command", "device": device_id, "message": message})
        return asyncio.run_coroutine_threadsafe(self.send_device(device_id, message), self.loop).result(8)

    def run(self, coro) -> None:
        if self.loop:
            asyncio.run_coroutine_threadsafe(coro, self.loop)

    # dashboards
    def publish(self, org_id: str, message: dict) -> None:
        """Event-loop thread only."""
        self._deliver(org_id, message)
        bus.post({"op": "publish", "org": org_id, "message": message})

    def _deliver(self, org_id: str, message: dict) -> None:
        for c in self.dashboards:
            if c.org_id == org_id:
                self._put(c, message)

    def publish_threadsafe(self, org_id: str, message: dict) -> None:
        if self.loop:
            self.loop.call_soon_threadsafe(self._deliver, org_id, message)
            bus.send_now({"op": "publish", "org": org_id, "message": message})

    def publish_telemetry(self, conn: DeviceConn, data: dict) -> None:
        self._deliver_telemetry(conn.org_id, conn.session_id, data)
        if self._watched(conn.org_id, conn.session_id, remote_only=True):
            bus.post({"op": "telemetry", "org": conn.org_id, "session": conn.session_id, "data": data}, droppable=True)

    def _deliver_telemetry(self, org_id: str, session_id: str, data: dict) -> None:
        for c in self.dashboards:
            if c.org_id == org_id and c.watching == session_id and c.queue.qsize() < 5:
                self._put(c, {"type": "telemetry", "session_id": session_id, "data": data})

    def _put(self, c: DashboardConn, message: dict) -> None:
        try:
            c.queue.put_nowait(message)
        except asyncio.QueueFull:
            log.warning("dashboard connection too slow; closing it so it can resynchronise")
            asyncio.ensure_future(self._close(c.ws, 4408))

    async def sync_streaming(self) -> None:
        """Ask devices for telemetry only while somebody is watching."""
        self.announce_watching()
        await self._apply_streaming()

    async def _apply_streaming(self) -> None:
        for conn in list(self.devices.values()):
            want = self._watched(conn.org_id, conn.session_id)
            if want != conn.streaming:
                conn.streaming = want
                await conn.send({"type": "telemetry", "enabled": want})


hub = Hub()
