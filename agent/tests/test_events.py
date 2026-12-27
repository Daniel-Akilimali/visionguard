import pytest
from conftest import SID, T0, Clip, obs

from visionguard_agent.events.engine import EventEngine
from visionguard_shared import EventType as E
from visionguard_shared import default_profile


@pytest.fixture
def clip():
    c = Clip(EventEngine(default_profile(), SID))
    c.run(2)  # settled, face announced
    c.updates.clear()
    return c


def kinds(updates):
    return [(u.change.value, u.event.type.value) for u in updates]


def test_single_frames_never_raise_events(clip):
    for _ in range(20):
        clip.run(0.1, head="left")
        clip.run(1.0)
    assert clip.updates == []


def test_continuous_behaviour_is_one_event_with_true_duration(clip):
    start = clip.t
    clip.run(5, head="left")
    clip.run(2)
    assert kinds(clip.updates) == [("opened", "HEAD_TURN_LEFT"), ("closed", "HEAD_TURN_LEFT")]
    opened, closed = (u.event for u in clip.updates)
    assert opened.id == closed.id and closed.revision == 2
    assert (closed.started_at - T0).total_seconds() == pytest.approx(start, abs=0.05)
    assert closed.duration_s == pytest.approx(4.9, abs=0.15)
    assert (closed.ended_at - closed.started_at).total_seconds() == pytest.approx(closed.duration_s, abs=0.05)
    assert 0.8 <= closed.confidence <= 1


def test_brief_detection_dropout_does_not_split(clip):
    clip.run(1.6, head="down"); clip.run(0.4); clip.run(1.6, head="down"); clip.run(2)
    assert kinds(clip.updates) == [("opened", "HEAD_DOWN"), ("closed", "HEAD_DOWN")]


def test_escalates_once_and_notifies_only_on_change(clip):
    clip.run(20, faces=0)
    assert kinds(clip.updates) == [("opened", "FACE_NOT_DETECTED"), ("escalated", "FACE_NOT_DETECTED")]
    assert clip.updates[-1].event.severity == "red" and clip.updates[-1].event.duration_s == pytest.approx(10, abs=0.2)
    assert all(u.notify for u in clip.updates)
    clip.run(2)
    assert not any(u.notify for u in clip.updates[2:])


def test_recurrence_in_cooldown_merges_silently(clip):
    clip.run(3, head="right"); clip.run(2); clip.run(3, head="right"); clip.run(8)
    assert kinds(clip.updates) == [(c, "HEAD_TURN_RIGHT") for c in ("opened", "closed", "reopened", "closed")]
    last = clip.updates[-1].event
    assert last.occurrences == 2 and last.duration_s == pytest.approx(5.8, abs=0.3)
    assert sum(u.notify for u in clip.updates) == 1
    clip.run(3, head="right")
    assert clip.updates[-1].event.id != last.id  # after the cooldown it is a new event


def test_merging_is_bounded(clip):
    for _ in range(40):
        clip.run(2, head="left"); clip.run(2)
    assert len({u.event.id for u in clip.updates}) >= 2


def test_multiple_faces_is_red(clip):
    clip.run(2, faces=2)
    assert clip.updates[0].event.type == E.MULTIPLE_FACES and clip.updates[0].event.severity == "red"
    assert clip.updates[0].event.details == {"faces": 2}


def test_head_turn_suppresses_gaze_and_calibration_suppresses_both(clip):
    clip.run(3, head="left", gaze="left")
    assert {u.event.type for u in clip.updates} == {E.HEAD_TURN_LEFT}
    clip.run(6); clip.updates.clear()
    clip.run(4, head="left", gaze="left", calibrating=True)
    assert clip.updates == []
    clip.run(3, gaze="right")
    assert clip.updates[0].event.type == E.LOOKING_AWAY


def test_camera_loss_is_not_reported_as_absence(clip):
    clip.run(5, camera=False)
    assert kinds(clip.updates) == [("opened", "CAMERA_DISCONNECTED")]
    clip.run(2)
    assert kinds(clip.updates)[1:] == [("closed", "CAMERA_DISCONNECTED"), ("opened", "FACE_DETECTED")]


def test_turn_beyond_tracking_range_is_a_turn_not_an_absence(clip):
    clip.run(1, head="left"); clip.run(3, faces=0, head="left", carried=True)
    assert {u.event.type for u in clip.updates} == {E.HEAD_TURN_LEFT}


def test_stall_is_reported_as_interruption(clip):
    clip.run(3, head="left")
    clip.t += 30
    clip.run(0.1)
    assert kinds(clip.updates)[1:] == [("closed", "HEAD_TURN_LEFT"), ("opened", "MONITORING_INTERRUPTED")]
    assert clip.updates[-1].event.duration_s == pytest.approx(30, abs=0.3)


def test_disabled_modules_and_rules():
    p = default_profile()
    p.modules.gaze = False
    p.rules[E.HEAD_UP].enabled = False
    c = Clip(EventEngine(p, SID)); c.run(1); c.updates.clear()
    c.run(5, gaze="left"); c.run(5, head="up")
    assert c.updates == []


def test_finish_closes_open_events(clip):
    clip.run(3, head="left")
    o = obs(clip.t)
    done = clip.engine.finish(o.t, o.wall)
    assert kinds(done) == [("closed", "HEAD_TURN_LEFT")] and done[0].event.ended_at


def test_lowered_head_is_noticed_after_a_second_and_red_after_four(clip):
    clip.run(3, head="down"); clip.run(2, faces=0, head="down", carried=True)  # bowed until the face is lost
    assert kinds(clip.updates) == [("opened", "HEAD_DOWN"), ("escalated", "HEAD_DOWN")]
    assert clip.updates[1].event.duration_s == pytest.approx(4, abs=0.2)


def test_a_single_face_scan_is_not_a_second_person(clip):
    clip.run(0.5, faces=2); clip.run(2)
    assert clip.updates == []
