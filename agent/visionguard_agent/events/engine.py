"""Event engine: converts per-frame observations into deduplicated, structured events.

Each event type has its own small state machine:

  idle -> pending (behaviour seen) -> active (persisted >= min_duration: event raised)
       -> closed (behaviour gone > release) -> merged back if it recurs within the cooldown

One continuous behaviour therefore produces one event, updated as it evolves.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from visionguard_shared import CATEGORY_BY_TYPE, EventRecord, EventRule, EventType, MonitoringProfile, Severity

from ..vision.types import Observation

STALL_S = 5.0          # no observation for this long: monitoring itself was interrupted
MAX_MERGE_SPAN_S = 60  # recurring behaviour starts a fresh event at least this often


class Change(StrEnum):
    OPENED = "opened"
    ESCALATED = "escalated"
    CLOSED = "closed"
    REOPENED = "reopened"


@dataclass(slots=True)
class EventUpdate:
    change: Change
    event: EventRecord

    @property
    def notify(self) -> bool:
        """Only new or worsening yellow/red events interrupt anybody."""
        return self.change in (Change.OPENED, Change.ESCALATED) and self.event.severity != Severity.GREEN


_HEAD = {"left": EventType.HEAD_TURN_LEFT, "right": EventType.HEAD_TURN_RIGHT,
         "up": EventType.HEAD_UP, "down": EventType.HEAD_DOWN}


class _Tracker:
    def __init__(self, type_: EventType, rule: EventRule, release_s: float, session_id: str):
        self.type, self.rule, self.release_s, self.session_id = type_, rule, release_s, session_id
        self.record: EventRecord | None = None
        self.active = False
        self._begin: float | None = None      # start of the current uninterrupted episode
        self._last_true = 0.0
        self._observed = 0.0                  # observed seconds in earlier merged episodes
        self._opened_t = self._closed_t = 0.0
        self._hits = self._frames = 0
        self._quality = 0.0

    @property
    def pending_progress(self) -> float:
        if self._begin is None:
            return 0.0
        if self.active or self.rule.min_duration_s == 0:
            return 1.0
        return min(max((self._last_true - self._begin) / self.rule.min_duration_s, 0.01), 1.0)

    def update(self, on: bool, obs: Observation, details: dict) -> EventUpdate | None:
        if self._begin is not None:
            self._frames += 1
        if on:
            if self._begin is None:
                self._begin = obs.t
                self._hits, self._frames, self._quality = 0, 1, 0.0
            self._hits += 1
            self._quality += obs.quality
            self._last_true = obs.t
            return self._on_true(obs, details)
        if self._begin is not None and obs.t - self._last_true > self.release_s:
            return self.close(obs.t, obs.wall)
        return None

    def _on_true(self, obs: Observation, details: dict) -> EventUpdate | None:
        held = obs.t - self._begin
        if not self.active:
            if held < self.rule.min_duration_s:
                return None
            self.active = True
            start_wall = obs.wall - timedelta(seconds=held)
            if self._can_merge():
                self.record = self.record.model_copy(update={
                    "ended_at": None, "occurrences": self.record.occurrences + 1})
                return self._emit(Change.REOPENED, held, details)
            self._observed, self._opened_t = 0.0, self._begin
            self.record = EventRecord(
                id=str(uuid.uuid4()), revision=1, session_id=self.session_id, type=self.type,
                category=CATEGORY_BY_TYPE[self.type], severity=self.rule.severity,
                started_at=start_wall, duration_s=round(held, 2),
                confidence=self._confidence(), details=details)
            return EventUpdate(Change.OPENED, self.record)
        limit = self.rule.escalate_after_s
        if limit is not None and self.record.severity != Severity.RED and self._observed + held >= limit:
            self.record = self.record.model_copy(update={"severity": Severity.RED})
            return self._emit(Change.ESCALATED, held, details)
        return None

    def _can_merge(self) -> bool:
        return (self.record is not None and self.rule.cooldown_s > 0
                and self._begin - self._closed_t <= self.rule.cooldown_s
                and self._begin - self._opened_t <= MAX_MERGE_SPAN_S)

    def _emit(self, change: Change, held: float, details: dict | None = None) -> EventUpdate:
        update = {"revision": self.record.revision + 1, "duration_s": round(self._observed + held, 2),
                  "confidence": self._confidence()}
        if details:
            update["details"] = details
        self.record = self.record.model_copy(update=update)
        return EventUpdate(change, self.record)

    def _confidence(self) -> float | None:
        """Share of frames supporting the event x image quality. A signal measure, not an accuracy claim."""
        if CATEGORY_BY_TYPE[self.type] == "system" or not self._frames:
            return None
        return round(min(self._hits / self._frames, 1.0) * self._quality / max(self._hits, 1), 2)

    def close(self, t: float, wall: datetime) -> EventUpdate | None:
        begin, was_active = self._begin, self.active
        self._begin, self.active = None, False
        if not was_active:
            return None
        held = self._last_true - begin
        ended = max(wall - timedelta(seconds=t - self._last_true), self.record.started_at)
        self.record = self.record.model_copy(update={"ended_at": ended})
        result = self._emit(Change.CLOSED, held)
        self._observed += held
        self._closed_t = self._last_true
        return result


class EventEngine:
    def __init__(self, profile: MonitoringProfile, session_id: str):
        self.profile, self.session_id = profile, session_id
        self._trackers = {t: _Tracker(t, r, profile.release_s, session_id)
                          for t, r in profile.rules.items()
                          if r.enabled and t != EventType.MONITORING_INTERRUPTED}
        self._last: Observation | None = None
        self._face_announced = False
        self.level = 0.0  # 0..1 display-only indicator of recent off-normal observations

    # -- conditions ---------------------------------------------------------
    def _conditions(self, obs: Observation) -> dict[EventType, bool]:
        m, present = self.profile.modules, obs.camera_ok and obs.face_count > 0
        carried = bool(obs.extras.get("carried"))  # turned beyond the trackable range
        judge = (present or carried) and not obs.calibrating
        head = obs.extras.get("head", "forward")
        gaze = obs.extras.get("gaze", "center")
        cond = {
            EventType.CAMERA_DISCONNECTED: not obs.camera_ok,
            EventType.FACE_DETECTED: m.presence and present and not self._face_announced,
            EventType.FACE_NOT_DETECTED: m.presence and obs.camera_ok and obs.face_count == 0 and not carried,
            EventType.MULTIPLE_FACES: m.multiple_faces and obs.camera_ok
                                      and obs.face_count >= self.profile.thresholds.multiple_faces_min,
            EventType.PHONE_DETECTED: m.phone and obs.camera_ok and bool(obs.extras.get("phones")),
            # Gaze is unreliable on a turned head, and the head event already covers that behaviour.
            EventType.LOOKING_AWAY: m.gaze and judge and head == "forward" and gaze not in ("center", "closed"),
        }
        for name, type_ in _HEAD.items():
            cond[type_] = m.head_pose and judge and head == name
        return cond

    @staticmethod
    def _details(type_: EventType, obs: Observation) -> dict:
        d: dict = {}
        if type_ in _HEAD.values() and obs.pose:
            d = {"yaw": round(obs.pose.yaw, 1), "pitch": round(obs.pose.pitch, 1), "roll": round(obs.pose.roll, 1)}
            if obs.extras.get("carried"):
                d["beyond_tracking_range"] = True
        elif type_ == EventType.LOOKING_AWAY and obs.gaze:
            d = {"direction": obs.extras.get("gaze"), "gaze_x": round(obs.gaze.x, 2), "gaze_y": round(obs.gaze.y, 2)}
        elif type_ == EventType.MULTIPLE_FACES:
            d = {"faces": obs.face_count}
        elif type_ == EventType.PHONE_DETECTED:
            d = {"phone_match": round(max(obs.extras["phones"]) * 100)}
        return d

    # -- main entry ---------------------------------------------------------
    def update(self, obs: Observation) -> list[EventUpdate]:
        updates: list[EventUpdate] = []
        if self._last is not None and obs.t - self._last.t > STALL_S:
            updates += self._interrupted(self._last, obs)
        dt = min(obs.t - self._last.t, 1.0) if self._last else 0.0

        cond = self._conditions(obs)
        for type_, tracker in self._trackers.items():
            if type_ == EventType.FACE_DETECTED:
                continue
            u = tracker.update(cond[type_], obs, self._details(type_, obs) if cond[type_] else {})
            if u:
                updates.append(u)
        updates += self._face_detected(cond[EventType.FACE_DETECTED], obs)

        off = any(v for k, v in cond.items() if k != EventType.FACE_DETECTED)
        self.level = min(1.0, self.level + dt / 6) if off else max(0.0, self.level - dt / 12)
        self._last = obs
        return updates

    def _face_detected(self, on: bool, obs: Observation) -> list[EventUpdate]:
        """A point-in-time marker, raised when a face first appears and after each recorded absence."""
        absence = self._trackers.get(EventType.FACE_NOT_DETECTED)
        camera = self._trackers.get(EventType.CAMERA_DISCONNECTED)
        if (absence and absence.active) or (camera and camera.active):
            self._face_announced = False
        tracker = self._trackers.get(EventType.FACE_DETECTED)
        if tracker is None:
            return []
        u = tracker.update(on, obs, {})
        if u and u.change == Change.OPENED:
            self._face_announced = True
            closed = tracker.close(obs.t, obs.wall)
            closed.change = Change.OPENED  # opened and closed in one step
            return [closed]
        return []

    def _interrupted(self, last: Observation, obs: Observation) -> list[EventUpdate]:
        updates = [u for tr in self._trackers.values() if (u := tr.close(last.t, last.wall))]
        rule = self.profile.rules[EventType.MONITORING_INTERRUPTED]
        if rule.enabled:
            updates.append(EventUpdate(Change.OPENED, make_interruption(
                self.session_id, rule.severity, last.wall, obs.wall, "processing_stalled")))
        return updates

    @property
    def pending(self) -> tuple[EventType, float, bool] | None:
        """The most relevant ongoing behaviour: (type, progress to event 0..1, already raised)."""
        live = [(t, tr.pending_progress, tr.active, tr.rule.severity == Severity.RED) for t, tr in self._trackers.items()
                if tr.pending_progress > 0 and t != EventType.FACE_DETECTED]
        return max(live, key=lambda x: (x[2], x[3], x[1]))[:3] if live else None

    @property
    def active_severity(self) -> Severity:
        sev = [tr.record.severity for tr in self._trackers.values() if tr.active]
        return Severity.RED if Severity.RED in sev else Severity.YELLOW if Severity.YELLOW in sev else Severity.GREEN

    def finish(self, t: float, wall: datetime) -> list[EventUpdate]:
        return [u for tr in self._trackers.values() if (u := tr.close(t, wall))]


def make_interruption(session_id: str, severity: Severity, start: datetime, end: datetime, reason: str) -> EventRecord:
    end = max(end, start)
    return EventRecord(
        id=str(uuid.uuid4()), revision=1, session_id=session_id,
        type=EventType.MONITORING_INTERRUPTED, category=CATEGORY_BY_TYPE[EventType.MONITORING_INTERRUPTED],
        severity=severity, started_at=start, ended_at=end,
        duration_s=round((end - start).total_seconds(), 2), details={"reason": reason})
