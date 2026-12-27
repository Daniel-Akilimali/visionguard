"""Store, controller, pipeline fault handling and local console security."""
import hashlib

import pytest
from conftest import SID, wait_for
from fastapi.testclient import TestClient

from visionguard_agent.camera.devices import CameraDevice, resolve
from visionguard_agent.cloud.client import PairingError, normalize_url
from visionguard_agent.controller import AgentController, ControllerError
from visionguard_agent.events.engine import make_interruption
from visionguard_agent.local.app import create_app
from visionguard_agent.pipeline import MonitoringPipeline
from visionguard_agent.store import LocalStore
from visionguard_agent.vision.analyzer import FrameAnalyzer
from visionguard_shared import MonitoringProfile, SessionRecord, SessionState, Severity


class NoFaces:
    """Stands in for the landmark model where the test is about faults, not vision."""

    def detect(self, frame, t):
        return []

    def close(self):
        pass


@pytest.fixture
def make_controller(tmp_path, fake_driver):
    _, camera = fake_driver
    made = []

    def make(**kw):
        def factory(dev, profile, cb):
            return MonitoringPipeline(camera(), profile, cb, lambda p: FrameAnalyzer(p, NoFaces()))

        c = AgentController(tmp_path, use_keyring=False, pipeline_factory=factory,
                            lister=lambda: [CameraDevice(0, "Test driver")], **kw)
        made.append(c)
        return c

    yield make
    for c in made:
        try:
            c.shutdown()
        except Exception:
            pass


def test_store_ordering_coalescing_and_ack_race(tmp_path):
    s = LocalStore(tmp_path / "x.db")
    rec = SessionRecord(id=SID, revision=1, state=SessionState.ACTIVE)
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    s.save_session(rec, True)
    ev = make_interruption(SID, Severity.RED, now, now, "x")
    s.save_event(ev, True)
    in_flight = s.pending()
    s.save_session(rec.model_copy(update={"revision": 2, "state": SessionState.ENDED}), True)
    s.acknowledge([(i["seq"], i["revision"]) for i in in_flight])
    left = s.pending()
    assert [(i["kind"], i["revision"]) for i in left] == [("session", 2)]  # newer state survives the ack
    assert left[0]["seq"] == in_flight[0]["seq"]


def test_camera_unplug_and_replug_produce_events(make_controller, fake_driver):
    driver, _ = fake_driver
    c = make_controller()
    sid = c.start_session(consent=True).id
    assert wait_for(lambda: c.pipeline.telemetry()["camera"]["connected"])
    driver.plugged = False
    assert wait_for(lambda: any(e.type == "CAMERA_DISCONNECTED" for e in c.store.session_events(sid)))
    driver.plugged = True
    assert wait_for(lambda: any(e.type == "CAMERA_DISCONNECTED" and e.ended_at for e in c.store.session_events(sid)))
    c.stop_session("test")
    assert c.pipeline is None and c.session is None


def test_consent_is_mandatory(make_controller):
    c = make_controller()
    with pytest.raises(ControllerError):
        c.start_session(consent=False)
    assert c.session is None and c.pipeline is None


def test_unpaired_session_is_never_queued_for_upload(make_controller):
    c = make_controller()
    c.start_session(consent=True)
    c.stop_session("test")
    assert c.store.outbox_size() == 0


def test_restart_recovers_interrupted_session(make_controller):
    c = make_controller()
    c.store.set("cloud", {"url": "http://localhost:1", "device_id": "x", "device_name": "d", "organisation": "o"})
    sid = c.start_session(consent=True).id
    assert wait_for(lambda: any(e.type == "FACE_NOT_DETECTED" for e in c.store.session_events(sid)))
    c.pipeline.camera.stop(); c.pipeline._stop.set(); c.pipeline._thread.join()  # simulate a crash
    again = make_controller()
    events = {e.type.value: e for e in again.store.session_events(sid)}
    assert events["FACE_NOT_DETECTED"].ended_at and "MONITORING_INTERRUPTED" in events
    states = [i["payload"]["state"] for i in again.store.pending() if i["kind"] == "session"]
    assert states == ["interrupted"]
    c.session = None


def test_camera_resolution_prefers_name_over_index():
    cams = [CameraDevice(0, "New cam"), CameraDevice(1, "HP HD Camera")]
    assert resolve(cams, 0, "HP HD Camera").index == 1
    assert resolve(cams, 0, "Gone") is None
    assert resolve(cams, 1, None).index == 1


@pytest.mark.parametrize("raw,want", [("localhost:8000", "http://localhost:8000"), ("a.example.com/", "https://a.example.com"),
                                      ("http://127.0.0.1:8000/x", "http://127.0.0.1:8000")])
def test_url_normalisation(raw, want):
    assert normalize_url(raw) == want


def test_plain_http_to_remote_host_is_refused():
    with pytest.raises(PairingError):
        normalize_url("http://monitor.example.com")


class TestConsoleSecurity:
    BASE = "http://127.0.0.1:8765"

    @pytest.fixture
    def app(self, make_controller):
        self.controller = make_controller()
        return create_app(self.controller, "k" * 40, 8765)

    def test_needs_key_host_and_origin(self, app):
        with TestClient(app, base_url=self.BASE) as http:
            assert http.get("/api/state").status_code == 401
            assert http.get("/").status_code == 401
            assert http.get("/", params={"key": "wrong"}).status_code == 401
            assert http.get("/", params={"key": "k" * 40}).status_code == 200
            assert http.get("/api/state").status_code == 200
            assert http.get("/api/state", headers={"host": "evil.example"}).status_code == 421
            assert http.post("/api/preview/start").status_code == 403
            assert http.post("/api/preview/start", headers={"origin": "https://evil.example"}).status_code == 403
            r = http.post("/api/session/start", json={"consent": False}, headers={"origin": self.BASE})
            assert r.status_code == 409 and "consent" in r.json()["detail"]

    async def test_preview_needs_live_grant(self, app):
        c = self.controller
        with TestClient(app, base_url=self.BASE) as http:
            assert http.get("/preview.mjpg").status_code == 403
            session = c.start_session(consent=True)
            grant = {"type": "preview.grant", "session_id": session.id, "expires_in": 60,
                     "token_hash": hashlib.sha256(b"tok").hexdigest()}
            await c._on_command(grant)
            assert c.preview_allowed("tok") and not c.preview_allowed("other")
            assert http.get("/preview.mjpg", params={"token": "other"}).status_code == 403
            c.stop_session("test")
            assert not c.preview_allowed("tok")


def test_profile_rejects_nonsense():
    with pytest.raises(ValueError):
        MonitoringProfile(sensitivity=9)
    with pytest.raises(ValueError):
        MonitoringProfile.model_validate({"rules": {"CHEATING": {}}})
