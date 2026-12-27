"""Head orientation from the Face Landmarker's metric head transform."""
from __future__ import annotations

import math

import numpy as np

from .types import HeadPose

FORWARD, LEFT, RIGHT, UP, DOWN = "forward", "left", "right", "up", "down"


def estimate_head_pose(transform: np.ndarray | None) -> HeadPose | None:
    """Decompose the 4x4 transform. Camera space is x right, y up, z towards the viewer."""
    if transform is None:
        return None
    r = np.asarray(transform, dtype=float)[:3, :3]
    norms = np.linalg.norm(r, axis=0)
    if not np.all(np.isfinite(norms)) or norms.min() < 1e-6:
        return None
    r = r / norms
    fx, fy, fz = r[:, 2]  # where the nose points
    yaw = math.degrees(math.atan2(fx, fz))
    pitch = math.degrees(math.asin(max(-1.0, min(1.0, fy))))
    roll = math.degrees(math.atan2(r[1, 0], r[0, 0]))
    return HeadPose(yaw, pitch, roll)


def classify_head(pose: HeadPose, yaw_deg: float, up_deg: float, down_deg: float,
                  current: str = FORWARD, hysteresis: float = 0.8) -> str:
    """Dominant direction beyond its threshold; the current direction is easier to keep than to enter."""
    ratios = {
        LEFT: pose.yaw / yaw_deg,
        RIGHT: -pose.yaw / yaw_deg,
        UP: pose.pitch / up_deg,
        DOWN: -pose.pitch / down_deg,
    }
    if current in ratios:
        ratios[current] /= hysteresis
    best = max(ratios, key=ratios.__getitem__)
    return best if ratios[best] >= 1.0 else FORWARD
