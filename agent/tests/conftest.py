from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from visionguard_agent.camera.capture import Camera
from visionguard_agent.camera.devices import CameraDevice
from visionguard_agent.vision.types import Gaze, HeadPose, Observation

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
SID = "00000000-0000-4000-8000-000000000001"


def obs(t: float, *, faces: int = 1, head: str = "forward", gaze: str = "center", camera: bool = True, **extra):
    return Observation(t=t, wall=T0 + timedelta(seconds=t), camera_ok=camera, face_count=faces if camera else 0,
                       pose=HeadPose(0, 0, 0) if faces else None, gaze=Gaze(0, 0, 0.3) if faces else None,
                       calibrating=extra.pop("calibrating", False), extras={"head": head, "gaze": gaze, **extra})


class Clip:
    """Feeds an engine with observations on a fixed 10 fps clock."""

    def __init__(self, engine):
        self.engine, self.t, self.updates = engine, 100.0, []

    def run(self, seconds: float, **kw):
        out = []
        for _ in range(round(seconds * 10)):
            out += self.engine.update(obs(self.t, **kw))
            self.t += 0.1
        self.updates += out
        return out


class FakeCapture:
    """Test double for the *driver*, used only to provoke faults a real webcam cannot produce on demand."""

    plugged = True

    def __init__(self):
        self.released = False

    def read(self):
        time.sleep(0.01)
        if not type(self).plugged:
            return False, None
        return True, np.full((48, 64, 3), 90, np.uint8)

    def release(self):
        self.released = True


@pytest.fixture
def fake_driver():
    class Driver(FakeCapture):
        plugged = True

    def opener(index, w, h):
        return Driver() if Driver.plugged else None

    device = CameraDevice(0, "Test driver")
    return Driver, lambda: Camera(device, opener=opener, lister=lambda: [device] if Driver.plugged else [])


def wait_for(predicate, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return False
