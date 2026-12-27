"""Finds mobile phones in the picture (D-FINE-S object detector, ONNX Runtime, CPU).

The model needs far longer than one video frame, so it works on its own thread and looks at the newest
frame every second or two; face tracking keeps its full speed. It alternates between the whole picture
and a closer look at the area around the person's hands. One uncertain look is never enough: a phone
counts once it is seen clearly, or in two of three consecutive looks.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger(__name__)

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "phone_dfine_s.onnx"
INPUT = 448           # finds as many phones as 640 in half the time (docs/TESTING.md)
PHONE_CLASS = 67      # "cell phone" in the 80 COCO classes
CLEAR_MARGIN = 0.3    # this far above the threshold, a single look is enough
MIN_SIZE = 0.06       # share of the picture; at a desk a phone is larger, and tiny finds are mostly wrong
STALE_S = 20.0        # no look finished for this long: the last answer no longer means anything


@dataclass(slots=True, frozen=True)
class Phone:
    score: float
    box: tuple[float, float, float, float]  # x0, y0, x1, y1 as shares of the picture


class PhoneModel:
    def __init__(self, model_path: Path = MODEL_PATH):
        import onnxruntime as ort  # heavy import: defer until needed

        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")  # idle threads must not burn a core
        options.enable_cpu_mem_arena = False  # hand memory back between looks
        self._session = ort.InferenceSession(model_path.read_bytes(), options, providers=["CPUExecutionProvider"])

    def __call__(self, bgr: np.ndarray, min_score: float) -> list[Phone]:
        shrink = max(bgr.shape[:2]) > INPUT
        x = cv2.resize(bgr, (INPUT, INPUT), interpolation=cv2.INTER_AREA if shrink else cv2.INTER_LINEAR)
        x = x[..., ::-1].astype(np.float32).transpose(2, 0, 1)[None] / 255
        logits, boxes = self._session.run(["logits", "pred_boxes"], {"pixel_values": x})
        scores = 1 / (1 + np.exp(-logits[0, :, PHONE_CLASS]))
        found = []
        for i in np.argsort(-scores):
            if scores[i] < min_score:
                break
            cx, cy, w, h = (float(v) for v in boxes[0, i])
            if all(abs(cx - (p.box[0] + p.box[2]) / 2) > w / 2 or abs(cy - (p.box[1] + p.box[3]) / 2) > h / 2 for p in found):
                found.append(Phone(float(scores[i]), (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)))
        return found


def hands_area(w: int, h: int, person_x: float | None) -> tuple[int, int, int]:
    """(left, top, side) of the closer look: a square at the bottom of the picture, below the face."""
    side = int(min(h, w * 0.6))
    centre = (0.5 if person_x is None else person_x) * w
    return int(min(max(centre - side / 2, 0), w - side)), h - side, side


class PhoneConfirmer:
    """Decides from successive looks whether a phone is really there."""

    def __init__(self) -> None:
        self.threshold = 0.5
        self.reset()

    def reset(self) -> None:
        self._looks: deque[bool] = deque(maxlen=3)
        self.phones: list[Phone] = []  # confirmed

    @property
    def undecided(self) -> bool:
        """Something was seen in the last look, or the confirmed phone was not: look again at once."""
        return bool(self._looks) and self._looks[-1] != bool(self.phones)

    def feed(self, seen: list[Phone]) -> list[Phone]:
        seen = [p for p in seen if p.score >= self.threshold]
        self._looks.append(bool(seen))
        clear = any(p.score >= min(self.threshold + CLEAR_MARGIN, 0.95) for p in seen)
        if seen and (self.phones or clear or sum(self._looks) >= 2):
            self.phones = seen
        elif not any(list(self._looks)[-2:]):  # gone only after two looks without it
            self.phones = []
        return self.phones


class PhoneWatcher:
    def __init__(self, load: Callable[[], Callable[[np.ndarray, float], list[Phone]]] = PhoneModel,
                 clock: Callable[[], float] = time.monotonic):
        self._load, self._clock = load, clock
        self._confirm = PhoneConfirmer()
        self._wake = threading.Condition()
        self._job: tuple[np.ndarray, float | None] | None = None
        self._phones: list[Phone] = []
        self._looked_at = clock()
        self._generation = 0
        self._busy = self._closed = False
        self._thread: threading.Thread | None = None
        self.error: str | None = None
        self.enabled = True

    def configure(self, enabled: bool, threshold: float) -> None:
        with self._wake:
            self.enabled = enabled
            self._confirm.threshold = threshold
            self._confirm.reset()
            self._phones, self._job = [], None
            self._generation += 1  # a look already under way belongs to the previous session

    @property
    def wants_frame(self) -> bool:
        return self.enabled and not self._busy and self._job is None and self.error is None

    def offer(self, frame: np.ndarray, person_x: float | None) -> None:
        """Hand over the newest frame. Never blocks on the model."""
        with self._wake:
            if self._closed:
                return
            self._job = (frame, person_x)
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="phone-detector", daemon=True)
                self._thread.start()
            self._wake.notify()

    def phones(self) -> list[Phone]:
        with self._wake:
            return self._phones if self.enabled and self._clock() - self._looked_at < STALE_S else []

    def _run(self) -> None:
        try:
            model = self._load()
        except Exception as exc:  # noqa: BLE001 - everything else keeps working, and the person is told
            log.exception("phone detector failed to start")
            self.error = f"Phone detection is not available: {exc}"
            return
        close_up = False
        while True:
            with self._wake:
                self._busy = False
                self._wake.wait_for(lambda: self._job is not None or self._closed)
                if self._closed:
                    return
                (frame, person_x), self._job, self._busy = self._job, None, True
                generation, minimum = self._generation, self._confirm.threshold
            began = self._clock()
            try:
                h, w = frame.shape[:2]
                x, y, side = hands_area(w, h, person_x) if close_up else (0, 0, 0)
                seen = model(frame[y:y + side, x:x + side] if close_up else frame, minimum)
                if close_up:
                    seen = [Phone(p.score, ((p.box[0] * side + x) / w, (p.box[1] * side + y) / h,
                                            (p.box[2] * side + x) / w, (p.box[3] * side + y) / h)) for p in seen]
                seen = [p for p in seen if max(p.box[2] - p.box[0], p.box[3] - p.box[1]) >= MIN_SIZE]
            except Exception:  # noqa: BLE001 - one bad look must not end the search
                log.exception("phone detection failed on one frame")
                seen = []
            with self._wake:
                now = self._clock()
                self._looked_at = now
                if generation == self._generation:
                    self._phones = self._confirm.feed(seen)
                    if not self._confirm.undecided and not self._phones:
                        close_up = not close_up  # stay with the view that shows it
                    # Leave processor time for the face, more of it on slow computers.
                    pause = 0.0 if self._confirm.undecided else min(max((now - began) / 2, 0.3), 1.5)
                    self._wake.wait_for(lambda: self._closed, timeout=pause)

    def close(self) -> None:
        with self._wake:
            self._closed = True
            self._wake.notify_all()
        if self._thread:
            self._thread.join(timeout=10)
