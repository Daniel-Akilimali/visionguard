import math

import numpy as np
import pytest

from visionguard_agent.vision import gaze as gz
from visionguard_agent.vision import head_pose as hp
from visionguard_agent.vision.analyzer import NeutralCalibrator
from visionguard_agent.vision.landmarks import FaceLandmarkDetector, deduplicate
from visionguard_agent.vision.preprocess import LowLightCorrector, classify_lighting, fit, measure_brightness
from visionguard_agent.vision.presence import PresenceMonitor
from visionguard_agent.vision.smoothing import OneEuro
from visionguard_agent.vision.types import Face, Gaze, HeadPose


def rotation(yaw=0.0, pitch=0.0, roll=0.0, scale=1.0):
    y, p, r = map(math.radians, (yaw, -pitch, roll))
    ry = np.array([[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]])
    rx = np.array([[1, 0, 0], [0, math.cos(p), -math.sin(p)], [0, math.sin(p), math.cos(p)]])
    rz = np.array([[math.cos(r), -math.sin(r), 0], [math.sin(r), math.cos(r), 0], [0, 0, 1]])
    m = np.eye(4)
    m[:3, :3] = ry @ rx @ rz * scale
    return m


@pytest.mark.parametrize("yaw,pitch", [(0, 0), (30, 0), (-45, 0), (0, 25), (0, -30), (20, -15)])
def test_pose_recovers_known_angles(yaw, pitch):
    pose = hp.estimate_head_pose(rotation(yaw, pitch, scale=1.7))
    assert pose.yaw == pytest.approx(yaw, abs=0.01)
    assert pose.pitch == pytest.approx(pitch, abs=0.01)


def test_pose_roll_and_invalid_input():
    assert hp.estimate_head_pose(rotation(roll=12)).roll == pytest.approx(12, abs=0.01)
    assert hp.estimate_head_pose(None) is None
    assert hp.estimate_head_pose(np.zeros((4, 4))) is None


def test_head_classes_and_hysteresis():
    c = lambda y, p, cur="forward": hp.classify_head(HeadPose(y, p, 0), 25, 16, 16, cur)
    assert [c(0, 0), c(30, 0), c(-30, 0), c(0, 20), c(0, -20)] == ["forward", "left", "right", "up", "down"]
    assert c(40, -18) == "left"            # dominant axis wins
    assert c(22, 0) == "forward" and c(22, 0, "left") == "left"  # harder to enter than to keep


def eye_points(dx=0.0, dy=0.0, opening=0.3):
    pts = np.zeros((478, 2), np.float32)
    for a, b, iris, top, bottom, x0 in ((33, 133, 468, 159, 145, 100), (362, 263, 473, 386, 374, 200)):
        w = 40
        pts[a], pts[b] = (x0, 100), (x0 + w, 100)
        pts[iris] = (x0 + w / 2 + dx * w / 2, 100 - dy * w / 2)
        pts[top], pts[bottom] = (x0 + w / 2, 100 - opening * w / 2), (x0 + w / 2, 100 + opening * w / 2)
    return pts


@pytest.mark.parametrize("dx,dy,want", [(0, 0, "center"), (.5, 0, "left"), (-.5, 0, "right"), (0, .3, "up"), (0, -.3, "down")])
def test_gaze_directions(dx, dy, want):
    g = gz.estimate_gaze(eye_points(dx, dy))
    assert (g.x, g.y) == pytest.approx((dx, dy), abs=0.01)
    assert gz.classify_gaze(g, 0.3, 0.16) == want


def test_gaze_is_independent_of_head_roll():
    a = math.radians(20)
    r = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    g = gz.estimate_gaze((eye_points(0.4, 0.1) @ r.T).astype(np.float32))
    assert (g.x, g.y) == pytest.approx((0.4, 0.1), abs=0.01)


def test_blink_is_not_a_gaze_direction():
    assert gz.classify_gaze(gz.estimate_gaze(eye_points(0.6, 0, opening=0.05)), 0.3, 0.16) == "closed"


def test_presence_states():
    p = PresenceMonitor(prolonged_after_s=5)
    assert p.update(0, True, 1) == "present"
    assert p.update(1, True, 0) == "absent"
    assert p.update(6.1, True, 0) == "prolonged_absence"
    assert p.update(7, False, 0) == "camera_disconnected"
    assert p.update(8, True, 0) == "absent"  # clock restarts: absence was not observed without a camera


def test_smoothing_reduces_jitter_but_follows_movement():
    rng, f = np.random.default_rng(1), OneEuro(1.0, 0.03)
    noise = [rng.normal(0, 2) for _ in range(100)]
    out = [f(n, i / 12) for i, n in enumerate(noise)]
    assert np.std(out[20:]) < 0.6 * np.std(noise[20:])
    for i in range(12):
        last = f(40, 100 / 12 + i / 12)
    assert last > 36


def feed(c, poses, start=0.0):
    for i, (yaw, pitch) in enumerate(poses):
        c.feed(start + i / 10, HeadPose(yaw, pitch, 0), Gaze(0.05, 0.1, 0.3))
    return start + len(poses) / 10


def test_calibration_removes_camera_offset():
    c = NeutralCalibrator(1.0)
    feed(c, [(8, -6)] * 12)
    assert c.done and c.offsets == pytest.approx((8, -6, 0.05, 0.1))


def test_calibration_waits_out_looking_down_or_moving_at_the_start():
    c = NeutralCalibrator(1.0)
    t = feed(c, [(0, -2)] * 4 + [(0, -28)] * 15)
    assert not c.done
    t = feed(c, [(-18 + 3 * i, 0) for i in range(12)], t)
    assert not c.done
    feed(c, [(2, -3)] * 20, t)
    assert c.done and c.offsets[:2] == pytest.approx((2, -3), abs=1)


def test_calibration_gives_up_without_inventing_an_offset():
    c = NeutralCalibrator(1.0)
    feed(c, [(50, 0)] * 105)
    assert c.done and c.offsets == (0, 0, 0, 0)


def test_duplicate_detections_count_once():
    a = np.array([[0, 0], [100, 100]], np.float32)
    faces = [Face(a, None), Face(a + 5, None), Face(a + 300, None)]
    assert len(deduplicate(faces)) == 2


def test_box_on_a_tracked_face_is_the_same_person():
    tracked = Face(np.array([[0, 0], [50, 50], [100, 100]], np.float32), np.eye(4))
    box = lambda x, y, s: Face(np.array([[x, y], [x + s, y + s]], np.float32), None)
    assert deduplicate([tracked, box(20, 30, 45)]) == [tracked]
    assert len(deduplicate([tracked, box(85, 0, 60)])) == 2


def test_detectors_load_and_find_nobody_in_an_empty_picture():
    d = FaceLandmarkDetector()
    assert d.detect(np.full((360, 640, 3), 128, np.uint8), 0.0) == []
    d.close()


def test_lighting_and_resolution_handling():
    dark = np.full((720, 1280, 3), 20, np.uint8)
    assert classify_lighting(measure_brightness(dark)) == "dark"
    assert fit(dark).shape == (360, 640, 3)
    assert LowLightCorrector()(dark, 20).mean() > 50
    normal = np.full((48, 64, 3), 120, np.uint8)
    assert LowLightCorrector()(normal, 120) is normal
