"""Real agent code against a real server process over real sockets. Run with the agent's environment:

    agent/.venv/Scripts/python -m pytest tests
"""
import asyncio
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import numpy as np
import pytest

from visionguard_agent.camera.capture import Camera
from visionguard_agent.camera.devices import CameraDevice
from visionguard_agent.controller import AgentController
from visionguard_agent.pipeline import MonitoringPipeline
from visionguard_agent.vision.analyzer import FrameAnalyzer

ROOT = Path(__file__).parents[1]
BIN = "Scripts" if sys.platform == "win32" else "bin"
SERVER_PYTHON = Path(os.environ.get("VG_SERVER_PYTHON", ROOT / "server/.venv" / BIN / ("python.exe" if sys.platform == "win32" else "python")))
FAST = {"heartbeat_s": 0.5, "max_backoff_s": 1.0}


class Server:
    def __init__(self, folder: Path):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.env = os.environ | {"VG_DATABASE_URL": f"sqlite:///{(folder / 'cloud.db').as_posix()}", "VG_LOG_LEVEL": "WARNING"}
        subprocess.run([SERVER_PYTHON, "-m", "alembic", "upgrade", "head"], cwd=ROOT / "server", env=self.env, check=True)

    def start(self):
        self.process = subprocess.Popen([SERVER_PYTHON, "-m", "uvicorn", "visionguard_server.main:app", "--port", str(self.port), "--log-level", "warning"],
                                        cwd=ROOT / "server", env=self.env)
        for _ in range(150):
            try:
                if httpx.get(self.url + "/healthz", timeout=1).status_code == 200:
                    return
            except httpx.HTTPError:
                time.sleep(0.1)
        raise RuntimeError("server did not start")

    def kill(self):
        self.process.kill()
        self.process.wait()


class Driver:
    def read(self):
        time.sleep(0.02)
        return True, np.full((48, 64, 3), 90, np.uint8)

    def release(self):
        pass


class NoFaces:
    def detect(self, frame, t):
        return []

    def close(self):
        pass


@pytest.fixture(scope="module")
def server():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        s = Server(Path(folder))
        s.start()
        yield s
        s.kill()


@pytest.fixture
async def world(server, tmp_path):
    device = CameraDevice(0, "Test driver")
    factory = lambda dev, profile, cb: MonitoringPipeline(
        Camera(device, opener=lambda *_: Driver(), lister=lambda: [device]), profile, cb, lambda p: FrameAnalyzer(p, NoFaces()))
    agent = AgentController(tmp_path, use_keyring=False, pipeline_factory=factory, lister=lambda: [device], cloud_options=FAST)
    task = asyncio.create_task(agent.run())
    async with httpx.AsyncClient(base_url=server.url, timeout=10) as http:
        r = await http.post("/api/auth/register", json={"email": f"{tmp_path.name}@example.com", "name": "Op", "password": "correct horse battery", "organisation": "Acme"})
        http.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        code = (await http.post("/api/devices/pairing-code")).json()["code"]
        await agent.cloud.pair(server.url, code, "Desk")
        assert await until(lambda: agent.cloud.status == "online")
        yield agent, http
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await asyncio.to_thread(agent.shutdown)
    agent.store.close()


async def until(check, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        r = check()
        if asyncio.iscoroutine(r):
            r = await r
        if r:
            return r
        await asyncio.sleep(0.05)
    return False


async def get_session(http, sid):
    return (await http.get(f"/api/sessions/{sid}")).json()


async def test_remote_request_needs_local_consent_and_events_arrive(world):
    agent, http = world
    did = agent.cloud.link["device_id"]
    s = (await http.post("/api/sessions", json={"device_id": did, "title": "Exam"})).json()
    assert await until(lambda: agent.request)
    assert agent.pipeline is None  # the camera stays off until the person agrees
    await asyncio.to_thread(agent.answer_request, True)
    assert await until(lambda: _state(http, s["id"], "active"))

    async def absent():
        items = (await http.get("/api/events", params={"type": "FACE_NOT_DETECTED"})).json()["items"]
        return items and items[0]["session_id"] == s["id"]
    assert await until(absent)
    await http.post(f"/api/sessions/{s['id']}/stop")
    assert await until(lambda: _state(http, s["id"], "ended"))
    done = await get_session(http, s["id"])
    assert done["end_reason"] == "ended_by_operator" and done["consent_at"]
    event = (await http.get("/api/events", params={"type": "FACE_NOT_DETECTED"})).json()["items"][0]
    assert event["ended_at"] and agent.pipeline is None and agent.store.outbox_size() == 0


async def _state(http, sid, want):
    r = await http.get(f"/api/sessions/{sid}")
    if r.status_code == 404:  # a session started on the device is unknown here until its first message arrives
        return False
    return r.raise_for_status().json()["state"] == want


async def test_declined_request(world):
    agent, http = world
    s = (await http.post("/api/sessions", json={"device_id": agent.cloud.link["device_id"]})).json()
    assert await until(lambda: agent.request)
    await asyncio.to_thread(agent.answer_request, False)
    assert await until(lambda: _state(http, s["id"], "declined"))
    assert agent.pipeline is None


async def test_outage_buffers_events_then_synchronises_without_loss(server, world):
    agent, http = world
    session = await asyncio.to_thread(lambda: agent.start_session(consent=True, title="Outage"))
    assert await until(lambda: _state(http, session.id, "active"))
    server.kill()
    try:
        assert await until(lambda: agent.cloud.status == "offline")
        assert await until(lambda: any(e.type == "FACE_NOT_DETECTED" for e in agent.store.session_events(session.id)))
        await asyncio.to_thread(agent.stop_session, "ended_by_participant")  # the whole ending happens offline
        assert agent.store.outbox_size() > 0
        local = {e.id: e for e in agent.store.session_events(session.id)}
    finally:
        await asyncio.to_thread(server.start)
    assert await until(lambda: agent.cloud.status == "online" and agent.store.outbox_size() == 0)
    remote = {e["id"]: e for e in (await http.get("/api/events", params={"session_id": session.id})).json()["items"]}
    assert remote.keys() == local.keys()
    assert all(remote[i]["duration_s"] == local[i].duration_s and remote[i]["ended_at"] for i in local)
    assert (await get_session(http, session.id))["state"] == "ended"


async def test_revoked_device_disconnects_and_unpairs(world):
    agent, http = world
    await http.delete(f"/api/devices/{agent.cloud.link['device_id']}")
    assert await until(lambda: agent.cloud.status == "unpaired")
    assert agent.cloud.link is None
