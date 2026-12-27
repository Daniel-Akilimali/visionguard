"""Outbound-only link to the cloud: pairing, short-lived tokens, WebSocket, outbox delivery."""
from __future__ import annotations

import asyncio
import json
import logging
import platform
import random
import socket
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

import httpx
import websockets

from .. import __version__
from ..credentials import CredentialVault
from ..store import LocalStore

log = logging.getLogger(__name__)
LOOPBACK = {"localhost", "127.0.0.1", "::1"}


class PairingError(Exception):
    pass


class Unpaired(Exception):
    """The cloud no longer accepts this device."""


def normalize_url(url: str) -> str:
    """Require TLS for anything that is not this computer."""
    url = url.strip().rstrip("/")
    if "://" not in url:
        host = url.split("/")[0].split(":")[0]
        url = ("http://" if host in LOOPBACK else "https://") + url
    parts = urlsplit(url)
    if not parts.hostname or parts.scheme not in ("http", "https"):
        raise PairingError("Enter a valid server address, for example https://monitoring.example.com")
    if parts.scheme == "http" and parts.hostname not in LOOPBACK:
        raise PairingError("An https:// address is required for servers that are not on this computer")
    return f"{parts.scheme}://{parts.netloc}"


class CloudClient:
    def __init__(self, store: LocalStore, vault: CredentialVault,
                 on_command: Callable[[dict], Awaitable[None]],
                 telemetry: Callable[[], dict | None], heartbeat: Callable[[], dict],
                 heartbeat_s: float = 10.0, max_backoff_s: float = 30.0):
        self.store, self.vault = store, vault
        self._on_command, self._telemetry, self._heartbeat = on_command, telemetry, heartbeat
        self._heartbeat_s, self._max_backoff = heartbeat_s, max_backoff_s
        self._wake = asyncio.Event()      # new outbox content
        self._retry = asyncio.Event()     # reconnect immediately
        self._acked = asyncio.Event()
        self._streaming = False
        self._ws = None
        self.status = "unpaired"          # unpaired | connecting | online | offline
        self.last_error: str | None = None

    @property
    def link(self) -> dict | None:
        return self.store.get("cloud")

    # -- pairing ------------------------------------------------------------
    async def pair(self, url: str, code: str, name: str | None = None) -> dict:
        url = normalize_url(url)
        body = {"code": code.strip().upper(), "name": (name or socket.gethostname())[:120],
                "platform": f"{platform.system()} {platform.release()}"[:120], "agent_version": __version__}
        try:
            async with httpx.AsyncClient(timeout=15) as http:
                r = await http.post(f"{url}/api/agent/pair", json=body)
        except httpx.HTTPError as exc:
            raise PairingError(f"Could not reach {url}") from exc
        if r.status_code != 200:
            try:
                detail = r.json().get("detail")
            except ValueError:
                detail = None
            raise PairingError(detail if isinstance(detail, str) else f"Pairing failed ({r.status_code})")
        data = r.json()
        self.vault.save(data["device_id"], data["device_secret"])
        self.store.set("cloud", {"url": url, "device_id": data["device_id"], "device_name": data["name"],
                                 "organisation": data["organisation"]})
        self.last_error = None
        self._retry.set()
        return self.link

    async def unpair(self) -> None:
        if link := self.link:
            self.vault.delete(link["device_id"])
        self.store.set("cloud", None)
        self.store.set("cloud_profile", None)
        self.store.clear_outbox()
        self.status = "unpaired"
        if self._ws:
            await self._ws.close()

    # -- connection loop ----------------------------------------------------
    def notify_outbox(self) -> None:
        self._wake.set()

    async def run(self) -> None:
        delay = 1.0
        while True:
            link = self.link
            if not link:
                self.status = "unpaired"
                await self._pause(3600)
                continue
            self.status = "connecting"
            try:
                await self._session(link)
                delay = 1.0
            except Unpaired as exc:
                log.warning("device rejected by cloud: %s", exc)
                self.last_error = "This device was removed from the organisation. Pair it again."
                await self.unpair()
                continue
            except (OSError, httpx.HTTPError, websockets.WebSocketException, TimeoutError, ValueError) as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"[:200]
                log.info("cloud link down: %s", self.last_error)
            if self.link:
                self.status = "offline"
                await self._pause(delay * random.uniform(0.7, 1.3))
                delay = min(delay * 2, self._max_backoff)

    async def _pause(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._retry.wait(), seconds)
        except TimeoutError:
            pass
        self._retry.clear()

    async def _token(self, link: dict) -> dict:
        secret = self.vault.load(link["device_id"])
        if not secret:
            raise Unpaired("device secret missing")
        async with httpx.AsyncClient(timeout=15) as http:
            r = await http.post(f"{link['url']}/api/agent/token",
                                json={"device_id": link["device_id"], "device_secret": secret})
        if r.status_code in (401, 403):
            raise Unpaired("credentials rejected")
        r.raise_for_status()
        return r.json()

    async def _session(self, link: dict) -> None:
        token = await self._token(link)
        ws_url = "ws" + link["url"][4:] + "/ws/agent"
        async with websockets.connect(
                ws_url, additional_headers={"Authorization": f"Bearer {token['access_token']}"},
                open_timeout=15, ping_interval=15, ping_timeout=15, max_size=1 << 20) as ws:
            self._ws, self.status, self.last_error, self._streaming = ws, "online", None, False
            self._wake.set()
            tasks = [asyncio.create_task(c) for c in (
                self._receive(ws), self._send_outbox(ws), self._send_heartbeat(ws),
                self._send_telemetry(ws), self._refresh(ws, link, token["expires_in"]))]
            try:
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for t in done:
                    t.result()
            finally:
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                self._ws = None

    async def _receive(self, ws) -> None:
        async for raw in ws:
            msg = json.loads(raw)
            kind = msg.get("type")
            if kind == "ack":
                self.store.acknowledge([(int(s), int(r)) for s, r in msg["items"]])
                for problem in msg.get("rejected", []):
                    log.error("cloud rejected a record: %s", problem)
                self._acked.set()
            elif kind == "telemetry":
                self._streaming = bool(msg.get("enabled"))
            else:
                try:
                    await self._on_command(msg)
                except Exception:  # noqa: BLE001 - a bad command must not drop the link
                    log.exception("command failed: %s", kind)
        if ws.close_code == 4403:
            raise Unpaired("revoked")

    async def _send_outbox(self, ws) -> None:
        while True:
            batch = self.store.pending(50)
            if not batch:
                await self._wake.wait()
                self._wake.clear()
                continue
            self._acked.clear()
            await ws.send(json.dumps({"type": "batch", "items": batch}))
            await asyncio.wait_for(self._acked.wait(), 20)  # no ack: reconnect and resend

    async def _send_heartbeat(self, ws) -> None:
        while True:
            await ws.send(json.dumps({"type": "heartbeat", "data": self._heartbeat()}))
            await asyncio.sleep(self._heartbeat_s)

    async def _send_telemetry(self, ws) -> None:
        while True:
            await asyncio.sleep(0.2)
            if self._streaming and (data := self._telemetry()) is not None:
                await ws.send(json.dumps({"type": "telemetry", "data": data}, separators=(",", ":")))

    async def _refresh(self, ws, link: dict, expires_in: float) -> None:
        while True:
            await asyncio.sleep(max(5.0, expires_in * 0.7))
            token = await self._token(link)
            expires_in = token["expires_in"]
            await ws.send(json.dumps({"type": "auth", "access_token": token["access_token"]}))
