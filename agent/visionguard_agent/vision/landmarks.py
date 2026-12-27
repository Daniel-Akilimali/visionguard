"""Face detection + 478-point landmark tracking (MediaPipe Face Landmarker, CPU)."""
from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np

from .types import Face

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "face_landmarker.task"


def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def deduplicate(faces: list[Face], max_iou: float = 0.4) -> list[Face]:
    """The tracker can briefly lock two landmark sets onto one face; count that as one person."""
    kept: list[Face] = []
    for face in faces:
        if all(_iou(face.box, other.box) < max_iou for other in kept):
            kept.append(face)
    return kept


class FaceLandmarkDetector:
    """One dedicated tracker follows the monitored person; a slower scan counts faces.

    A single-face tracker keeps its lock through larger head turns than a multi-face one,
    and avoids running the detector on every frame just to look for more people.
    """

    def __init__(self, max_faces: int = 4, scan_interval_s: float = 0.5, model_path: Path = MODEL_PATH):
        from mediapipe.tasks.python import BaseOptions, vision  # heavy import: defer until needed

        # Passed as bytes: native file loading fails on some non-ASCII Windows paths.
        model = model_path.read_bytes()
        threads = 2 if (os.cpu_count() or 1) > 1 else 1  # ~35% lower latency than one, same total CPU

        def create(mode, faces, detection, presence, tracking):
            return vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
                base_options=BaseOptions(model_asset_buffer=model, cpu_num_threads=threads), running_mode=mode, num_faces=faces,
                min_face_detection_confidence=detection, min_face_presence_confidence=presence,
                min_tracking_confidence=tracking, output_facial_transformation_matrixes=True))

        self._tracker = create(vision.RunningMode.VIDEO, 1, 0.5, 0.4, 0.4)
        self._scanner = create(vision.RunningMode.IMAGE, max_faces, 0.5, 0.5, 0.5)
        self.scan_interval_s = scan_interval_s
        self.scan_enabled = True
        self._last_ms = -1
        self._next_scan = 0.0
        self._others: list[Face] = []

    def detect(self, frame_bgr: np.ndarray, t: float) -> list[Face]:
        """Faces in the frame; the tracked person comes first."""
        import mediapipe as mp

        h, w = frame_bgr.shape[:2]
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB))
        ms = max(int(t * 1000), self._last_ms + 1)  # the task requires strictly increasing timestamps
        self._last_ms = ms
        primary = self._to_faces(self._tracker.detect_for_video(image, ms), w, h)
        if not self.scan_enabled:
            self._others = []
        elif t >= self._next_scan:
            self._next_scan = t + self.scan_interval_s
            self._others = self._to_faces(self._scanner.detect(image), w, h)
        if not primary and not self._others:
            return []
        return deduplicate(primary + self._others)

    @staticmethod
    def _to_faces(result, w: int, h: int) -> list[Face]:
        transforms = result.facial_transformation_matrixes or []
        return [Face(np.array([(p.x * w, p.y * h) for p in marks], dtype=np.float32),
                     np.asarray(transforms[i]) if i < len(transforms) else None)
                for i, marks in enumerate(result.face_landmarks)]

    def close(self) -> None:
        self._tracker.close()
        self._scanner.close()
