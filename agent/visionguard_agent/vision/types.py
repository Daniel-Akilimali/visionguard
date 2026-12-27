"""Plain data passed between vision modules. No module here knows about the cloud or UI."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import numpy as np


@dataclass(slots=True)
class Face:
    points: np.ndarray            # (478, 2) pixel coordinates; only two box corners if not tracked
    transform: np.ndarray | None  # 4x4 head transform (canonical face -> camera space)

    @property
    def tracked(self) -> bool:
        return len(self.points) > 2

    @property
    def box(self) -> tuple[float, float, float, float]:
        lo, hi = self.points.min(axis=0), self.points.max(axis=0)
        return float(lo[0]), float(lo[1]), float(hi[0]), float(hi[1])


@dataclass(slots=True, frozen=True)
class HeadPose:
    """Degrees. yaw > 0: subject's left. pitch > 0: up. roll > 0: counter-clockwise in the image."""
    yaw: float
    pitch: float
    roll: float


@dataclass(slots=True, frozen=True)
class Gaze:
    """Eye-in-head direction, in units of half an eye width. x > 0: subject's left. y > 0: up."""
    x: float
    y: float
    openness: float


@dataclass(slots=True)
class Observation:
    """Everything the event engine needs to know about one processed frame."""
    t: float                       # monotonic seconds
    wall: datetime                 # UTC
    camera_ok: bool = True
    face_count: int = 0
    pose: HeadPose | None = None
    gaze: Gaze | None = None
    quality: float = 1.0           # 0..1 image quality (lighting, face size)
    calibrating: bool = False
    extras: dict = field(default_factory=dict)
