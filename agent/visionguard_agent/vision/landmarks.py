"""Face detection + 478-point landmark tracking (MediaPipe Face Landmarker, CPU)."""
from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np

from .types import Face

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "face_landmarker.task"
FACE_BOX_PATH = MODEL_PATH.with_name("face_yunet.onnx")
BOX_SCORE = 0.7
MIN_FACE = 0.05  # share of the picture height; smaller faces are background


def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def _centre_in(a, b) -> bool:
    x, y = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
    return b[0] <= x <= b[2] and b[1] <= y <= b[3]


def deduplicate(faces: list[Face], max_iou: float = 0.4) -> list[Face]:
    """Two landmark sets, or landmarks and a plain box, on one face count as one person."""
    kept: list[Face] = []
    for face in faces:
        if all(_iou(face.box, k.box) < max_iou and (face.tracked or not _centre_in(face.box, k.box)) for k in kept):
            kept.append(face)
    return kept


class FaceLandmarkDetector:
    """One dedicated tracker follows the monitored person; a slower scan counts faces.

    A single-face tracker keeps its lock through larger head turns than a multi-face one,
    and avoids running the detector on every frame just to look for more people.
    The scan uses a face detector (YuNet) that also finds small, distant and partly turned faces,
    which the landmark model is not made for.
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
        self._boxes = cv2.FaceDetectorYN.create("onnx", np.frombuffer(FACE_BOX_PATH.read_bytes(), np.uint8),
                                                np.empty(0, np.uint8), (320, 320), BOX_SCORE)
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
            # Without a tracked person the landmark scan may find them again at once.
            found = [] if primary else self._to_faces(self._scanner.detect(image), w, h)
            # Compared now, not later: the person may have moved by the next frame.
            self._others = deduplicate(primary + found + self.find_boxes(frame_bgr))[len(primary):]
        faces = deduplicate(primary + self._others)
        # One face without landmarks cannot be measured: treated as not visible, like a face turned away.
        return faces if len(faces) > 1 or (faces and faces[0].tracked) else []

    def find_boxes(self, frame_bgr: np.ndarray) -> list[Face]:
        h, w = frame_bgr.shape[:2]
        self._boxes.setInputSize((w, h))
        found = self._boxes.detect(frame_bgr)[1]
        return [Face(np.array([(q[0], q[1]), (q[0] + q[2], q[1] + q[3])], np.float32), None)
                for q in (found if found is not None else ()) if q[3] >= MIN_FACE * h]

    @staticmethod
    def _to_faces(result, w: int, h: int) -> list[Face]:
        transforms = result.facial_transformation_matrixes or []
        return [Face(np.array([(p.x * w, p.y * h) for p in marks], dtype=np.float32),
                     np.asarray(transforms[i]) if i < len(transforms) else None)
                for i, marks in enumerate(result.face_landmarks)]

    def close(self) -> None:
        self._tracker.close()
        self._scanner.close()
