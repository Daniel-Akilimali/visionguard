"""Carries live messages between API instances over PostgreSQL LISTEN/NOTIFY.

Used only with VG_CLUSTER=true, for hosts that run several short-lived copies of the API. Nothing here is a source of
truth: records are in the database first, so a lost message only delays a screen refresh.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import threading
import time
import uuid
import zlib
from collections.abc import Callable

import psycopg
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from ..config import get_settings
from ..db import engine

log = logging.getLogger(__name__)
CHANNEL = "vg_bus"
CHUNK = 7000  # PostgreSQL limits one payload to 8000 bytes
INSTANCE = uuid.uuid4().hex[:12]


def _listen_connection() -> psycopg.Connection:
    s = get_settings()
    url = s.listen_database_url or s.database_url
    if "://" in url:
        url = "postgresql://" + url.split("://", 1)[1]
    return psycopg.connect(url, autocommit=True, prepare_threshold=None, connect_timeout=10,
                           keepalives=1, keepalives_idle=10, keepalives_interval=5, keepalives_count=2)


def _notify(channel: str, payloads: list[str]) -> None:
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        for p in payloads:
            c.execute(text("SELECT pg_notify(:c, :p)"), {"c": channel, "p": p})


def encode(message: dict) -> list[str]:
    data = base64.b85encode(zlib.compress(json.dumps(message, separators=(",", ":")).encode())).decode()
    parts = [data[i:i + CHUNK] for i in range(0, len(data), CHUNK)]
    ident = uuid.uuid4().hex[:12]
    return [f"{INSTANCE} {ident} {i} {len(parts)} {p}" for i, p in enumerate(parts)]


class Decoder:
    def __init__(self) -> None:
        self._parts: dict[str, dict[int, str]] = {}

    def feed(self, payload: str) -> tuple[str, dict] | None:
        sender, ident, i, n, data = payload.split(" ", 4)
        if int(n) > 1:
            if len(self._parts) > 100:  # leftovers of senders that died part-way
                self._parts.clear()
            got = self._parts.setdefault(ident, {})
            got[int(i)] = data
            if len(got) < int(n):
                return None
            del self._parts[ident]
            data = "".join(got[k] for k in range(int(n)))
        return sender, json.loads(zlib.decompress(base64.b85decode(data)))


class Bus:
    def __init__(self) -> None:
        self.enabled = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue | None = None
        self._stop = threading.Event()
        self._tasks: list[asyncio.Task] = []

    def start(self, on_message: Callable[[str, dict], None], on_gap: Callable[[], None]) -> None:
        """Event-loop thread. Both callbacks also run there."""
        self.enabled, self._loop, self._queue, self._stop = True, asyncio.get_running_loop(), asyncio.Queue(500), threading.Event()
        self._tasks = [asyncio.create_task(self._writer())]
        threading.Thread(target=self._listen, args=(self._loop, self._stop, on_message, on_gap), daemon=True, name="bus").start()

    def stop(self) -> None:
        self.enabled = False
        self._stop.set()
        for t in self._tasks:
            t.cancel()

    def _listen(self, loop, stop, on_message, on_gap) -> None:
        first, delay = True, 0.5
        while not stop.is_set():
            try:
                with _listen_connection() as conn:
                    conn.execute(f"LISTEN {CHANNEL}")
                    decoder, delay = Decoder(), 0.5
                    if not first:
                        loop.call_soon_threadsafe(on_gap)
                    first = False
                    while not stop.is_set():
                        for n in conn.notifies(timeout=2):
                            try:
                                got = decoder.feed(n.payload)
                            except Exception:  # noqa: BLE001 - one bad message must not stop the bus
                                log.exception("unreadable bus message")
                                continue
                            if got and got[0] != INSTANCE:
                                loop.call_soon_threadsafe(on_message, *got)
                        conn.execute("SELECT 1")  # notices a dead connection, e.g. after the host paused this instance
            except psycopg.Error as exc:
                log.warning("bus connection lost: %s", type(exc).__name__)
                stop.wait(delay)
                delay = min(delay * 2, 10)
            except RuntimeError:  # the event loop has closed
                return

    async def _writer(self) -> None:
        while True:
            message = await self._queue.get()
            try:
                await run_in_threadpool(self.send_now, message)
            finally:
                self._queue.task_done()

    def post(self, message: dict, droppable: bool = False) -> None:
        """Event-loop thread: send in order, without waiting."""
        if self.enabled and not (droppable and self._queue.qsize() > 10):
            try:
                self._queue.put_nowait(message)
            except asyncio.QueueFull:
                log.warning("bus queue full; message dropped")

    async def drain(self) -> None:
        """Wait for posted messages: the host may pause the instance once its last connection ends."""
        if self.enabled:
            try:
                await asyncio.wait_for(self._queue.join(), 3)
            except TimeoutError:
                log.warning("bus messages still pending")

    def send_now(self, message: dict) -> None:
        """Worker threads: returns once PostgreSQL has the message."""
        if not self.enabled:
            return
        try:
            _notify(CHANNEL, encode(message))
        except Exception as exc:  # noqa: BLE001 - live updates are best effort
            log.warning("bus send failed: %s", type(exc).__name__)

    def request(self, message: dict, timeout: float = 5) -> bool:
        """Worker threads: send, then wait until the instance that holds the device confirms delivery."""
        channel = "vg_ack_" + uuid.uuid4().hex
        try:
            with _listen_connection() as conn:
                conn.execute(f"LISTEN {channel}")
                for p in encode(message | {"ack": channel}):
                    conn.execute("SELECT pg_notify(%s, %s)", (CHANNEL, p))
                end = time.monotonic() + timeout
                while (left := end - time.monotonic()) > 0:
                    for n in conn.notifies(timeout=left, stop_after=1):
                        return n.payload == "1"
        except psycopg.Error as exc:
            log.warning("bus request failed: %s", type(exc).__name__)
        return False

    async def confirm(self, channel: str, ok: bool) -> None:
        await run_in_threadpool(_notify, channel, ["1" if ok else "0"])


bus = Bus()
