"""Turns raw frames into calibrated, smoothed observations."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from statistics import median

import numpy as np

from visionguard_shared import EventType, MonitoringProfile

from . import gaze as gz
from . import head_pose as hp
from .landmarks import FaceLandmarkDetector
from .phone import Phone, PhoneWatcher
from .preprocess import LowLightCorrector, classify_lighting, fit, measure_brightness
from .presence import PresenceMonitor
from .smoothing import VectorSmoother
from .types import Face, Gaze, HeadPose, Observation

MAX_POSE_OFFSET = 15.0   # degrees; beyond this it is a behaviour, not camera placement
MAX_GAZE_OFFSET = 0.2
CALIBRATION_RANGE = 20.0  # degrees from the camera axis that can still be a neutral pose
CALIBRATION_SPREAD = 8.0  # degrees of movement allowed while calibrating
CARRY_TURN_S = 4.0       # how long a turned or lowered head beyond the trackable range is still reported as such


def _clamp(v: float, limit: float) -> float:
    return max(-limit, min(limit, v))


class NeutralCalibrator:
    """Learns the person's neutral pose for this camera position.

    Only a steady, roughly camera-facing pose counts. Somebody who looks down or turns away at the
    start would otherwise shift the baseline and distort every later measurement.
    """

    def __init__(self, duration_s: float):
        self.duration_s = duration_s
        self.timeout_s = max(10.0, duration_s * 3)
        self.restart()

    def restart(self) -> None:
        self._start: float | None = None
        self._window: list[tuple[float, float, float, float, float]] = []  # t, yaw, pitch, gaze x, gaze y
        self.offsets = (0.0, 0.0, 0.0, 0.0)
        self.done = self.duration_s <= 0

    def feed(self, t: float, pose: HeadPose, gaze: Gaze | None) -> None:
        if self.done:
            return
        if self._start is None:
            self._start = t
        if abs(pose.yaw) > CALIBRATION_RANGE or abs(pose.pitch) > CALIBRATION_RANGE:
            self._window.clear()
        elif gaze is not None and gaze.openness >= gz.MIN_OPENNESS:
            self._window.append((t, pose.yaw, pose.pitch, gaze.x, gaze.y))
        w = self._window
        if len(w) >= 5 and t - w[0][0] >= self.duration_s:
            if all(max(c) - min(c) <= CALIBRATION_SPREAD for c in list(zip(*w))[1:3]):
                self._finish()
                return
            while w and t - w[0][0] >= self.duration_s * 0.75:  # moving: slide on and keep waiting
                w.pop(0)
        if t - self._start >= self.timeout_s:
            self._finish()  # never settled: use what there is, or no correction at all

    def _finish(self) -> None:
        if len(self._window) >= 5:
            _, yaw, pitch, gx, gy = (median(c) for c in zip(*self._window))
            self.offsets = (_clamp(yaw, MAX_POSE_OFFSET), _clamp(pitch, MAX_POSE_OFFSET),
                            _clamp(gx, MAX_GAZE_OFFSET), _clamp(gy, MAX_GAZE_OFFSET))
        self._window = []
        self.done = True


@dataclass(slots=True)
class FrameAnalysis:
    observation: Observation
    faces: list[Face] = field(default_factory=list)
    primary: Face | None = None
    frame: np.ndarray | None = None
    head: str = "unknown"
    gaze: str = "unknown"
    presence: str = "unknown"
    lighting: str = "unknown"
    phones: list[Phone] = field(default_factory=list)


class FrameAnalyzer:
    def __init__(self, profile: MonitoringProfile, detector: FaceLandmarkDetector | None = None,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc), phones: PhoneWatcher | None = None):
        self._phones = phones or (PhoneWatcher() if detector is None else None)
        self._detector = detector or FaceLandmarkDetector()
        self._now = now
        self._light = LowLightCorrector()
        self._brightness = 128.0
        self.configure(profile)

    def configure(self, profile: MonitoringProfile) -> None:
        self.profile = profile
        self._pose_f = VectorSmoother(3, profile.smoothing, beta=0.03)
        self._gaze_f = VectorSmoother(2, profile.smoothing, beta=1.0)
        absent = profile.rules[EventType.FACE_NOT_DETECTED].escalate_after_s
        self._presence = PresenceMonitor(absent if absent is not None else 10.0)
        self.calibrator = NeutralCalibrator(profile.calibration_s)
        self._head, self._gaze = hp.FORWARD, gz.CENTER
        self._turn_seen_t: float | None = None
        self._turn_pose: HeadPose | None = None
        if hasattr(self._detector, "scan_enabled"):
            self._detector.scan_enabled = profile.modules.multiple_faces
        if self._phones:
            wanted = profile.thresholds.phone_confidence / profile.sensitivity
            self._phones.configure(profile.modules.phone, min(max(wanted, 0.2), 0.95))

    @property
    def problem(self) -> str | None:
        return self._phones.error if self._phones and self._phones.enabled else None

    def camera_lost(self, t: float) -> FrameAnalysis:
        state = self._presence.update(t, False, 0)
        return FrameAnalysis(Observation(t, self._now(), camera_ok=False, quality=0.0), presence=state)

    def analyze(self, frame: np.ndarray, t: float) -> FrameAnalysis:
        p, thr = self.profile, self.profile.thresholds
        original, frame = frame, fit(frame)
        faces = self._detector.detect(self._light(frame, self._brightness), t)
        primary = faces[0] if faces and faces[0].tracked else None
        phones = self._look_for_phones(original, primary, frame.shape[1])
        # Used to correct the *next* frame: lighting changes slowly, and the face box is only known now.
        self._brightness = measure_brightness(frame, primary.box if primary else None)
        lighting = classify_lighting(self._brightness)

        pose = gaze = None
        if primary is not None:
            raw_pose = hp.estimate_head_pose(primary.transform)
            raw_gaze = gz.estimate_gaze(primary.points)
            if raw_pose is not None:
                yaw, pitch, roll = self._pose_f((raw_pose.yaw, raw_pose.pitch, raw_pose.roll), t)
                self.calibrator.feed(t, raw_pose, raw_gaze)
                oy, op, _, _ = self.calibrator.offsets
                pose = HeadPose(yaw - oy, pitch - op, roll)
            if raw_gaze is not None:
                blink = raw_gaze.openness < gz.MIN_OPENNESS
                if not blink:  # iris landmarks are meaningless while the lids are closed
                    gx, gy = self._gaze_f((raw_gaze.x, raw_gaze.y), t)
                    _, _, ox, oy2 = self.calibrator.offsets
                    gaze = Gaze(gx - ox, gy - oy2, raw_gaze.openness)
                else:
                    gaze = raw_gaze
        else:
            self._pose_f.reset()
            self._gaze_f.reset()

        s = p.sensitivity
        carried = False
        if pose:
            self._head = hp.classify_head(pose, thr.head_yaw_deg / s, thr.head_up_deg / s,
                                          thr.head_down_deg / s, self._head)
            self._turn_seen_t = t if self._head in (hp.LEFT, hp.RIGHT, hp.DOWN) else None
            self._turn_pose = pose
        elif self._turn_seen_t is not None and t - self._turn_seen_t <= CARRY_TURN_S:
            # The face vanished mid-turn: near-profile and bowed heads cannot be tracked, so this is most
            # likely the same movement continuing. After the limit it is reported as an absence.
            carried, pose = True, self._turn_pose
        else:
            self._head, self._turn_seen_t = hp.FORWARD, None
        self._gaze = gz.classify_gaze(gaze, thr.gaze_horizontal / s, thr.gaze_vertical / s,
                                      self._gaze) if gaze else gz.CENTER
        calibrating = primary is not None and not self.calibrator.done
        obs = Observation(
            t=t, wall=self._now(), face_count=len(faces), pose=pose, gaze=gaze,
            quality=self._quality(primary, frame.shape), calibrating=calibrating,
            extras={"head": self._head, "gaze": self._gaze, "carried": carried,
                    "phones": [p.score for p in phones]},
        )
        return FrameAnalysis(
            obs, faces, primary, frame,
            head=self._head if pose else "unknown", gaze=self._gaze if gaze else "unknown",
            presence=self._presence.update(t, True, len(faces)), lighting=lighting, phones=phones)

    def _look_for_phones(self, frame: np.ndarray, primary: Face | None, width: int) -> list[Phone]:
        if self._phones is None:
            return []
        if self._phones.wants_frame:
            person_x = (primary.box[0] + primary.box[2]) / 2 / width if primary else None
            self._phones.offer(self._light(frame, self._brightness), person_x)
        return self._phones.phones()

    def _quality(self, face: Face | None, shape) -> float:
        light = float(np.clip((self._brightness - 15) / 60, 0.2, 1.0))
        if face is None:
            return light
        width = (face.box[2] - face.box[0]) / shape[1]
        return light * float(np.clip(width / 0.15, 0.3, 1.0))

    def close(self) -> None:
        self._detector.close()
        if self._phones:
            self._phones.close()
