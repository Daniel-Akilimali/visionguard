"""Runs against the physical webcam. Skipped only when the computer has none."""
import time

import pytest
from conftest import wait_for

from visionguard_agent.camera.capture import Camera
from visionguard_agent.camera.devices import list_cameras
from visionguard_agent.pipeline import MonitoringPipeline
from visionguard_shared import default_profile

pytestmark = pytest.mark.camera


@pytest.fixture(scope="module")
def device():
    cams = list_cameras()
    if not cams:
        pytest.skip("no webcam connected")
    return cams[0]


def test_real_webcam_through_full_pipeline(device):
    events = []
    p = MonitoringPipeline(Camera(device), default_profile(), events.extend)
    p.start()
    try:
        assert wait_for(lambda: p.telemetry()["camera"]["connected"], 25), p.error
        p.begin_session("00000000-0000-4000-8000-000000000009", default_profile())
        p.add_viewer()
        first = p.jpeg()[0]
        time.sleep(6)
        t = p.telemetry()
        print(device.name, t["camera"]["resolution"], t["fps"], "fps", t["frame_ms"], "ms", t["lighting"], "faces", t["faces"])
        assert p.error is None
        assert t["fps"] > 5
        assert p.jpeg()[0] > first and p.jpeg()[1][:2] == b"\xff\xd8"
        assert events, "a person or their absence must have been observed"
    finally:
        p.stop()
