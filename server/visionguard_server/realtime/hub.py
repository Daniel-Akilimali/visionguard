"""In-process registry of live device and dashboard connections."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

from fastapi import WebSocket

log = logging.getLogger(__name__)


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

    # devices
    def online(self, device_id: str) -> bool:
        return device_id in self.devices

    def health(self, device_id: str) -> dict | None:
        conn = self.devices.get(device_id)
        return conn.health if conn else None

    async def attach_device(self, conn: DeviceConn) -> None:
        old = self.devices.get(conn.device_id)
        self.devices[conn.device_id] = conn
        if old:
            await self._close(old.ws, 4409)  # the newest connection wins
        self.publish(conn.org_id, {"type": "device", "device_id": conn.device_id, "online": True})

    def detach_device(self, conn: DeviceConn) -> bool:
        if self.devices.get(conn.device_id) is not conn:
            return False
        del self.devices[conn.device_id]
        self.publish(conn.org_id, {"type": "device", "device_id": conn.device_id, "online": False})
        return True

    async def kick_device(self, device_id: str) -> None:
        if conn := self.devices.get(device_id):
            await self._close(conn.ws, 4403)

    async def kick_user(self, user_id: str) -> None:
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

    def command(self, device_id: str, message: dict) -> bool:
        """From a worker thread: deliver to the device and wait for the write."""
        if not self.loop or device_id not in self.devices:
            return False
        return asyncio.run_coroutine_threadsafe(self.send_device(device_id, message), self.loop).result(8)

    def run(self, coro) -> None:
        if self.loop:
            asyncio.run_coroutine_threadsafe(coro, self.loop)

    # dashboards
    def publish(self, org_id: str, message: dict) -> None:
        """Event-loop thread only."""
        for c in self.dashboards:
            if c.org_id == org_id:
                self._put(c, message)

    def publish_threadsafe(self, org_id: str, message: dict) -> None:
        if self.loop:
            self.loop.call_soon_threadsafe(self.publish, org_id, message)

    def publish_telemetry(self, conn: DeviceConn, data: dict) -> None:
        for c in self.dashboards:
            if c.org_id == conn.org_id and c.watching == conn.session_id and c.queue.qsize() < 5:
                self._put(c, {"type": "telemetry", "session_id": conn.session_id, "data": data})

    def _put(self, c: DashboardConn, message: dict) -> None:
        try:
            c.queue.put_nowait(message)
        except asyncio.QueueFull:
            log.warning("dashboard connection too slow; closing it so it can resynchronise")
            asyncio.ensure_future(self._close(c.ws, 4408))

    async def sync_streaming(self) -> None:
        """Ask devices for telemetry only while somebody is watching."""
        for conn in list(self.devices.values()):
            want = conn.session_id is not None and any(
                c.watching == conn.session_id and c.org_id == conn.org_id for c in self.dashboards)
            if want != conn.streaming:
                conn.streaming = want
                await conn.send({"type": "telemetry", "enabled": want})


hub = Hub()
