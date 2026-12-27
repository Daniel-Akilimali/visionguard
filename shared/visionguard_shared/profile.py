"""Monitoring profile: every tunable of the detection and event engines.

New use cases (examinations, online assessments, ...) are new *profiles*; the
engine itself contains no use-case-specific logic.
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .enums import EventType, Severity


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EventRule(_Strict):
    enabled: bool = True
    severity: Severity = Severity.YELLOW
    min_duration_s: float = Field(1.5, ge=0, le=600, description="Behaviour must persist this long before an event is raised")
    cooldown_s: float = Field(5.0, ge=0, le=600, description="A recurrence within this window is merged into the previous event")
    escalate_after_s: float | None = Field(None, ge=0, le=3600, description="Raise severity to red after this much observed time")


class Modules(_Strict):
    presence: bool = True
    head_pose: bool = True
    gaze: bool = True
    multiple_faces: bool = True
    phone: bool = True


class Thresholds(_Strict):
    head_yaw_deg: float = Field(25, ge=5, le=80)
    head_up_deg: float = Field(16, ge=5, le=60)
    head_down_deg: float = Field(12, ge=5, le=60)
    gaze_horizontal: float = Field(0.30, ge=0.05, le=1)
    gaze_vertical: float = Field(0.16, ge=0.03, le=1)
    multiple_faces_min: int = Field(2, ge=2, le=4)
    phone_confidence: float = Field(0.5, ge=0.2, le=0.95, description="How sure the phone detector must be; lower finds more and errs more")


def _default_rules() -> dict[EventType, EventRule]:
    t, r, y, red, g = EventType, EventRule, Severity.YELLOW, Severity.RED, Severity.GREEN
    return {
        t.FACE_DETECTED: r(severity=g, min_duration_s=0.5, cooldown_s=0),
        t.FACE_NOT_DETECTED: r(severity=y, min_duration_s=2, cooldown_s=3, escalate_after_s=10),
        t.HEAD_TURN_LEFT: r(severity=y, min_duration_s=1.5, cooldown_s=5, escalate_after_s=8),
        t.HEAD_TURN_RIGHT: r(severity=y, min_duration_s=1.5, cooldown_s=5, escalate_after_s=8),
        t.HEAD_DOWN: r(severity=y, min_duration_s=1, cooldown_s=5, escalate_after_s=4),
        t.HEAD_UP: r(severity=y, min_duration_s=2, cooldown_s=5, escalate_after_s=12),
        t.LOOKING_AWAY: r(severity=y, min_duration_s=2, cooldown_s=5, escalate_after_s=12),
        # Longer than one face scan, so that two scans in a row must agree.
        t.MULTIPLE_FACES: r(severity=red, min_duration_s=0.7, cooldown_s=5),
        # The detector itself waits for a second look before it reports a phone.
        t.PHONE_DETECTED: r(severity=red, min_duration_s=0, cooldown_s=10),
        t.CAMERA_DISCONNECTED: r(severity=red, min_duration_s=1, cooldown_s=0),
        t.MONITORING_INTERRUPTED: r(severity=red, min_duration_s=0, cooldown_s=0),
    }


class MonitoringProfile(_Strict):
    modules: Modules = Field(default_factory=Modules)
    sensitivity: float = Field(1.0, ge=0.5, le=2.0, description="Above 1 lowers angular thresholds, below 1 raises them")
    thresholds: Thresholds = Field(default_factory=Thresholds)
    smoothing: float = Field(0.5, ge=0, le=1, description="0 = most responsive, 1 = smoothest")
    release_s: float = Field(0.6, ge=0.1, le=10, description="Gaps shorter than this do not end a behaviour")
    calibration_s: float = Field(2.0, ge=0, le=15, description="Neutral-pose calibration at session start")
    target_fps: int = Field(12, ge=4, le=30)
    share_landmarks: bool = Field(True, description="Send facial outline geometry (never imagery) to the live dashboard")
    rules: dict[EventType, EventRule] = Field(default_factory=_default_rules)

    @model_validator(mode="after")
    def _fill_missing_rules(self) -> "MonitoringProfile":
        for key, rule in _default_rules().items():
            self.rules.setdefault(key, rule)
        return self


def default_profile() -> MonitoringProfile:
    return MonitoringProfile()
