"""Approximate eye-in-head gaze from iris position within the eye.

This is a coarse estimate: lighting, glasses, camera height and individual anatomy
all affect it. It is only evaluated while the head is roughly forward.
"""
from __future__ import annotations

import numpy as np

from .types import Gaze

# (image-left corner, image-right corner, iris centre, upper lid, lower lid), unmirrored image
_EYES = ((33, 133, 468, 159, 145), (362, 263, 473, 386, 374))
CENTER, LEFT, RIGHT, UP, DOWN, CLOSED = "center", "left", "right", "up", "down", "closed"
MIN_OPENNESS = 0.14


def estimate_gaze(points: np.ndarray) -> Gaze | None:
    if points.shape[0] < 478:
        return None
    xs, ys, opens = [], [], []
    for a, b, iris, top, bottom in _EYES:
        pa, pb = points[a], points[b]
        axis = pb - pa
        width = float(np.hypot(*axis))
        if width < 4:  # too few pixels to say anything
            continue
        ux = axis / width
        up = np.array([ux[1], -ux[0]])  # image y grows downwards
        rel = points[iris] - (pa + pb) / 2
        half = width / 2
        xs.append(float(rel @ ux) / half)
        ys.append(float(rel @ up) / half)
        opens.append(abs(float((points[top] - points[bottom]) @ up)) / width)
    if not xs:
        return None
    return Gaze(float(np.mean(xs)), float(np.mean(ys)), float(np.mean(opens)))


def classify_gaze(gaze: Gaze, h_thr: float, v_thr: float,
                  current: str = CENTER, hysteresis: float = 0.8) -> str:
    if gaze.openness < MIN_OPENNESS:
        return CLOSED
    ratios = {LEFT: gaze.x / h_thr, RIGHT: -gaze.x / h_thr, UP: gaze.y / v_thr, DOWN: -gaze.y / v_thr}
    if current in ratios:
        ratios[current] /= hysteresis
    best = max(ratios, key=ratios.__getitem__)
    return best if ratios[best] >= 1.0 else CENTER
