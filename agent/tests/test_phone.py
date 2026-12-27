import threading

import numpy as np
import pytest
from conftest import SID, Clip, wait_for

from visionguard_agent.events.engine import EventEngine
from visionguard_agent.vision.analyzer import FrameAnalyzer
from visionguard_agent.vision.phone import MODEL_PATH, Phone, PhoneConfirmer, PhoneModel, PhoneWatcher, hands_area
from visionguard_shared import EventType as E
from visionguard_shared import default_profile

BOX = (0.4, 0.5, 0.6, 0.9)
WEAK, CLEAR = [Phone(0.55, BOX)], [Phone(0.92, BOX)]
FRAME = np.zeros((480, 640, 3), np.uint8)


def test_one_uncertain_look_is_not_a_phone():
    c = PhoneConfirmer()
    assert [bool(c.feed(s)) for s in (WEAK, [], [], WEAK, [], [])] == [False] * 6


def test_two_uncertain_looks_or_one_clear_look_are_a_phone():
    c = PhoneConfirmer()
    assert not c.feed(WEAK) and c.undecided  # looks again at once
    assert c.feed(WEAK) and not c.undecided
    assert PhoneConfirmer().feed(CLEAR)
    assert not PhoneConfirmer().feed([Phone(0.4, BOX)])


def test_one_missed_look_does_not_end_the_phone():
    c = PhoneConfirmer()
    c.feed(CLEAR)
    assert c.feed([]) and c.undecided
    assert c.feed(CLEAR) and c.feed([]) and not c.feed([])


@pytest.mark.parametrize("w,h,x", [(640, 480, 0.0), (640, 480, 1.0), (1280, 720, None), (360, 640, 0.5)])
def test_close_look_stays_inside_the_picture(w, h, x):
    left, top, side = hands_area(w, h, x)
    assert left >= 0 and left + side <= w and top + side == h and side > 0


def test_watcher_finds_a_phone_only_the_close_look_shows_and_reports_its_place():
    def load():
        return lambda img, minimum: [Phone(0.9, (0.0, 0.0, 0.5, 0.5))] if img.shape[0] == img.shape[1] else []
    w = PhoneWatcher(load)
    try:
        assert wait_for(lambda: (w.wants_frame and w.offer(FRAME, 0.5)) or w.phones())
        left, top, side = hands_area(640, 480, 0.5)
        assert w.phones()[0].box == pytest.approx((left / 640, top / 480, (left + side / 2) / 640, (top + side / 2) / 480))
    finally:
        w.close()


def test_tiny_finds_are_ignored():
    looks = []

    def load():
        return lambda img, minimum: looks.append(1) or [Phone(0.95, (0.5, 0.5, 0.52, 0.52))]
    w = PhoneWatcher(load)
    try:
        assert wait_for(lambda: (w.wants_frame and w.offer(FRAME, None)) or len(looks) >= 3) and w.phones() == []
    finally:
        w.close()


def test_new_session_does_not_inherit_a_phone_and_a_switched_off_detector_is_silent():
    started, release = threading.Event(), threading.Event()

    def load():
        def look(img, minimum):
            started.set(); release.wait(5)
            return CLEAR
        return look
    w = PhoneWatcher(load)
    try:
        w.offer(FRAME, None)
        assert started.wait(5)
        w.configure(False, 0.5)
        release.set()
        assert wait_for(lambda: not w._busy) and w.phones() == [] and not w.wants_frame
    finally:
        w.close()


def test_a_broken_detector_is_reported_and_does_not_stop_the_rest():
    def load():
        raise RuntimeError("no model")

    class NoFaces:
        def detect(self, frame, t): return []
        def close(self): pass
    a = FrameAnalyzer(default_profile(), NoFaces(), phones=PhoneWatcher(load))
    assert a.analyze(FRAME, 0.0).phones == []
    assert wait_for(lambda: a.problem) and "no model" in a.problem
    assert a.analyze(FRAME, 0.1).observation.camera_ok
    a.close()


def test_phone_is_one_red_event():
    clip = Clip(EventEngine(default_profile(), SID))
    clip.run(2); clip.updates.clear()
    clip.run(4, phones=[0.62, 0.87]); clip.run(2)
    assert [(u.change.value, u.event.type) for u in clip.updates] == [("opened", E.PHONE_DETECTED), ("closed", E.PHONE_DETECTED)]
    first = clip.updates[0]
    assert first.notify and first.event.severity == "red" and first.event.category == "phone" and first.event.details == {"phone_match": 87}


def test_phone_is_shown_before_a_lowered_head():
    clip = Clip(EventEngine(default_profile(), SID))
    clip.run(5, head="down"); clip.run(1, head="down", phones=[0.9])
    assert clip.engine.pending[0] == E.PHONE_DETECTED


def test_phone_module_can_be_switched_off():
    p = default_profile(); p.modules.phone = False
    clip = Clip(EventEngine(p, SID))
    clip.run(2); clip.updates.clear(); clip.run(3, phones=[0.9])
    assert clip.updates == []


def test_bundled_model_runs_and_sees_no_phone_in_an_empty_picture():
    assert MODEL_PATH.exists()
    assert PhoneModel()(np.full((480, 640, 3), 128, np.uint8), 0.5) == []
