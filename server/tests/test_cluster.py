"""Two API processes on one PostgreSQL database, as on hosts that run several copies. Skipped without VG_TEST_DATABASE_URL."""
import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
import websockets

URL = os.environ.get("VG_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="needs PostgreSQL")


def _start(**extra):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = os.environ | {"VG_DATABASE_URL": URL, "VG_CLUSTER": "true", "VG_CRON_SECRET": "cron-test-secret"} | extra
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "visionguard_server.main:app", "--port", str(port), "--log-level", "warning"],
                         cwd=Path(__file__).parents[1], env=env)
    return p, f"127.0.0.1:{port}"


@pytest.fixture(scope="module")
def pair_of_servers(schema):
    started = [_start(), _start()]
    for _, host in started:
        for _ in range(300):
            try:
                if httpx.get(f"http://{host}/healthz", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        else:
            raise RuntimeError("server did not start")
    time.sleep(1)  # both are listening on the bus
    yield [host for _, host in started]
    for p, _ in started:
        p.kill()
        p.wait()


async def wait_for(ws, kind, **match):
    async def read():
        while True:
            m = json.loads(await ws.recv())
            if m["type"] == kind and all(m.get(k) == v for k, v in match.items()):
                return m
    return await asyncio.wait_for(read(), 10)


async def register(http, email="admin@example.com"):
    r = await http.post("/api/auth/register", json={"email": email, "name": "A", "password": "correct horse battery", "organisation": "Acme"})
    assert r.status_code == 201, r.text
    http.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    return r.json()["access_token"]


async def pair(http, host):
    code = (await http.post("/api/devices/pairing-code")).json()["code"]
    d = (await http.post("/api/agent/pair", json={"code": code, "name": "Desk", "platform": "T", "agent_version": "1"})).json()
    t = (await http.post("/api/agent/token", json={"device_id": d["device_id"], "device_secret": d["device_secret"]})).json()["access_token"]
    return d["device_id"], lambda h=host: websockets.connect(f"ws://{h}/ws/agent", additional_headers={"Authorization": f"Bearer {t}"})


async def test_live_messages_cross_instances(pair_of_servers):
    a, b = pair_of_servers
    async with httpx.AsyncClient(base_url=f"http://{b}", timeout=20) as http:  # operator on B, device on A
        token = await register(http)
        did, connect = await pair(http, a)
        async with websockets.connect(f"ws://{b}/ws/dashboard") as dash:
            await dash.send(json.dumps({"type": "auth", "access_token": token}))
            await wait_for(dash, "ready")
            async with connect() as agent:
                await wait_for(agent, "welcome")
                await wait_for(dash, "device", online=True)
                assert (await http.get("/api/devices")).json()[0]["online"]
                assert (await http.get("/api/analytics/summary")).json()["devices_online"] == 1

                s = (await http.post("/api/sessions", json={"device_id": did, "title": "Exam"})).json()
                record = (await wait_for(agent, "session.request"))["record"]
                assert record["id"] == s["id"]

                await agent.send(json.dumps({"type": "batch", "items": [{"seq": 1, "kind": "session", "revision": 2, "payload": record | {
                    "revision": 2, "state": "active", "consent_at": "2026-01-01T10:00:00Z", "started_at": "2026-01-01T10:00:00Z"}}]}))
                await wait_for(agent, "ack")
                assert (await wait_for(dash, "session"))["session"]["id"] == s["id"]

                await agent.send(json.dumps({"type": "heartbeat", "data": {"session_id": s["id"], "fps": 9, "camera_connected": True}}))
                await dash.send(json.dumps({"type": "watch", "session_id": s["id"]}))
                assert (await wait_for(agent, "telemetry"))["enabled"]
                assert (await http.get("/api/devices")).json()[0]["health"]["fps"] == 9
                noise = os.urandom(12_000).hex()  # larger than one NOTIFY even when compressed
                await agent.send(json.dumps({"type": "telemetry", "data": {"session_id": s["id"], "outline": noise}}))
                assert (await wait_for(dash, "telemetry"))["data"]["outline"] == noise
                await dash.send(json.dumps({"type": "watch", "session_id": None}))
                assert not (await wait_for(agent, "telemetry"))["enabled"]

                grant = asyncio.create_task(wait_for(agent, "preview.grant"))
                r = await http.post(f"/api/sessions/{s['id']}/preview")
                assert r.status_code == 200 and (await grant)["session_id"] == s["id"]
                await http.post(f"/api/sessions/{s['id']}/stop")
                await wait_for(agent, "session.stop", session_id=s["id"])
            await wait_for(dash, "device", online=False)
            assert not (await http.get("/api/devices")).json()[0]["online"]


async def test_moving_and_revoking_devices(pair_of_servers):
    a, b = pair_of_servers
    async with httpx.AsyncClient(base_url=f"http://{b}", timeout=20) as http:
        await register(http)
        did, connect = await pair(http, a)
        async with connect(a) as old:
            await wait_for(old, "welcome")
            async with connect(b) as new:
                await wait_for(new, "welcome")
                await old.send(json.dumps({"type": "heartbeat", "data": {}}))
                await asyncio.wait_for(old.wait_closed(), 10)
                assert old.close_code == 4409
                assert (await http.get("/api/devices")).json()[0]["online"]
        async with connect(a) as agent:
            await wait_for(agent, "welcome")
            await http.delete(f"/api/devices/{did}")
            await asyncio.wait_for(agent.wait_closed(), 10)
            assert agent.close_code == 4403


async def test_sign_in_limit_is_shared(pair_of_servers):
    codes = []
    async with httpx.AsyncClient(timeout=20) as http:
        for i in range(10):
            r = await http.post(f"http://{pair_of_servers[i % 2]}/api/auth/login", json={"email": "x@example.com", "password": "wrong password"})
            codes.append(r.status_code)
    assert codes == [401] * 8 + [429] * 2


async def test_maintenance_call_needs_its_secret(pair_of_servers):
    async with httpx.AsyncClient(base_url=f"http://{pair_of_servers[0]}", timeout=20) as http:
        assert (await http.get("/api/internal/maintenance")).status_code == 404
        r = await http.get("/api/internal/maintenance", headers={"Authorization": "Bearer cron-test-secret"})
        assert r.status_code == 200


async def test_connections_rotate_before_the_host_closes_them(schema):
    p, host = await asyncio.to_thread(_start, VG_SOCKET_MAX_S="1")
    try:
        async with httpx.AsyncClient(base_url=f"http://{host}", timeout=20) as http:
            for _ in range(100):
                try:
                    await http.get("/healthz")
                    break
                except httpx.HTTPError:
                    await asyncio.sleep(0.1)
            await register(http)
            _, connect = await pair(http, host)
            async with connect() as agent:
                await wait_for(agent, "welcome")
                await asyncio.sleep(1.1)
                for _ in range(2):
                    await agent.send(json.dumps({"type": "heartbeat", "data": {}}))
                await asyncio.wait_for(agent.wait_closed(), 10)
                assert agent.close_code == 1001
            assert (await http.get("/api/devices")).json()[0]["online"]  # no offline flicker while it reconnects
    finally:
        p.kill()
        p.wait()
