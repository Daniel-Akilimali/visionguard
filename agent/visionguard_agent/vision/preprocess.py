"""Frame conditioning: bounded size and gentle low-light correction."""
from __future__ import annotations

import cv2
import numpy as np

DARK, DIM, GOOD, BRIGHT = "dark", "dim", "good", "bright"


def fit(frame: np.ndarray, max_side: int = 640) -> np.ndarray:
    h, w = frame.shape[:2]
    scale = max_side / max(h, w)
    if scale >= 1:
        return frame
    return cv2.resize(frame, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA)


def measure_brightness(frame: np.ndarray, box: tuple[float, float, float, float] | None = None) -> float:
    """Mean luma, of the face when known: a bright window behind a dark face is still bad lighting."""
    region = frame
    if box is not None:
        h, w = frame.shape[:2]
        x0, y0 = max(int(box[0]), 0), max(int(box[1]), 0)
        x1, y1 = min(int(box[2]), w), min(int(box[3]), h)
        if x1 - x0 > 8 and y1 - y0 > 8:
            region = frame[y0:y1, x0:x1]
    b, g, r = cv2.mean(region[::4, ::4])[:3]
    return 0.114 * b + 0.587 * g + 0.299 * r


def classify_lighting(brightness: float) -> str:
    if brightness < 25:
        return DARK
    if brightness < 60:
        return DIM
    return BRIGHT if brightness > 225 else GOOD


class LowLightCorrector:
    """Brightens dim frames with a cached gamma table; leaves normal frames untouched."""

    def __init__(self) -> None:
        self._gamma = 0.0
        self._lut: np.ndarray | None = None

    def __call__(self, frame: np.ndarray, brightness: float) -> np.ndarray:
        if brightness >= 70:
            return frame
        gamma = round(float(np.clip(np.log(95 / 255) / np.log(max(brightness, 8) / 255), 0.35, 1.0)), 1)
        if gamma != self._gamma:
            self._gamma = gamma
            self._lut = (np.linspace(0, 1, 256) ** gamma * 255).astype(np.uint8)
        return cv2.LUT(frame, self._lut)
