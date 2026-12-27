import os
import tempfile
from pathlib import Path

# Set VG_TEST_DATABASE_URL to run the suite against PostgreSQL.
_dir = tempfile.mkdtemp(prefix="vg-test-")
os.environ["VG_DATABASE_URL"] = os.environ.get("VG_TEST_DATABASE_URL") or f"sqlite:///{Path(_dir, 'test.db').as_posix()}"
os.environ["VG_MAINTENANCE_INTERVAL_S"] = "3600"

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from visionguard_server import security  # noqa: E402
from visionguard_server.db import Base, engine  # noqa: E402
from visionguard_server.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def schema():
    Base.metadata.drop_all(engine)
    with engine.begin() as c:
        c.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")
    command.upgrade(Config(str(Path(__file__).parents[1] / "alembic.ini")), "head")  # the real migrations, not create_all


@pytest.fixture(autouse=True)
def clean():
    with engine.begin() as c:
        for t in reversed(Base.metadata.sorted_tables):
            c.execute(t.delete())
    for limiter in (security.login_by_account, security.login_by_ip, security.pairing_by_ip, security.register_by_ip):
        limiter.clear()


@pytest.fixture
def http():
    with TestClient(app) as c:
        yield c


class Account:
    def __init__(self, http, email, org=None, invitation=None):
        body = {"email": email, "name": email.split("@")[0], "password": "correct horse battery", "organisation": org, "invitation": invitation}
        r = http.post("/api/auth/register", json=body)
        assert r.status_code == 201, r.text
        self.http, self.token, self.me = http, r.json()["access_token"], r.json()["user"]

    def call(self, method, path, **kw):
        return self.http.request(method, path, headers={"Authorization": f"Bearer {self.token}"}, **kw)

    def get(self, path, **kw):
        return self.call("GET", path, **kw)

    def post(self, path, json=None):
        return self.call("POST", path, json=json)

    def invite(self, email, role):
        r = self.post("/api/organisation/invitations", {"email": email, "role": role})
        return Account(self.http, email, invitation=r.json()["token"])

    def pair(self, name="Desk PC"):
        code = self.post("/api/devices/pairing-code").json()["code"]
        r = self.http.post("/api/agent/pair", json={"code": code, "name": name, "platform": "Test", "agent_version": "1.0.0"})
        assert r.status_code == 200, r.text
        d = r.json()
        t = self.http.post("/api/agent/token", json={"device_id": d["device_id"], "device_secret": d["device_secret"]})
        return d | {"token": t.json()["access_token"]}

    def agent(self, device):
        return self.http.websocket_connect("/ws/agent", headers={"Authorization": f"Bearer {device['token']}"})


@pytest.fixture
def admin(http):
    return Account(http, "admin@example.com", "Acme")


@pytest.fixture
def rival(http):
    return Account(http, "admin@rival.example.com", "Rival")
