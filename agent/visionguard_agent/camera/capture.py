"""Threaded webcam capture that always exposes the newest frame and reconnects by itself."""
from __future__ import annotations

import logging
import sys
import threading
import time
from collections.abc import Callable

import cv2
import numpy as np

from .devices import CameraDevice, list_cameras, resolve

log = logging.getLogger(__name__)

STALE_S = 2.0    # no new frame for this long: treat the camera as disconnected
STUCK_S = 12.0   # driver call never returned: abandon that thread and start over


def open_capture(index: int, width: int, height: int):
    # DirectShow first on Windows: its device order matches the names shown to the user.
    backends = {"win32": [cv2.CAP_DSHOW, cv2.CAP_MSMF], "linux": [cv2.CAP_V4L2, cv2.CAP_ANY]}
    for backend in backends.get(sys.platform, [cv2.CAP_ANY]):
        cap = cv2.VideoCapture(index, backend)
        if cap.isOpened():
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            ok, _ = cap.read()
            if ok:
                return cap
        cap.release()
    return None


class Camera:
    def __init__(self, device: CameraDevice, width: int = 640, height: int = 480,
                 opener: Callable = open_capture, lister: Callable[[], list[CameraDevice]] = list_cameras):
        self.device, self._size = device, (width, height)
        self._opener, self._lister = opener, lister
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._generation = 0
        self._frame: np.ndarray | None = None
        self._frame_id = 0
        self._frame_t = 0.0
        self._attempt_t = 0.0
        self.resolution: str | None = None

    def start(self) -> None:
        self._stop.clear()
        self._spawn()

    def _spawn(self) -> None:
        self._generation += 1
        self._attempt_t = time.monotonic()
        threading.Thread(target=self._run, args=(self._generation,), name="camera", daemon=True).start()

    def _alive(self, gen: int) -> bool:
        return not self._stop.is_set() and gen == self._generation

    def _run(self, gen: int) -> None:
        delay = 0.5
        while self._alive(gen):
            self._attempt_t = time.monotonic()
            cap = None
            try:
                # Re-resolve on every attempt: the index can change after re-plugging.
                device = resolve(self._lister(), self.device.index, self.device.name)
                cap = self._opener(device.index, *self._size) if device else None
                if cap is None:
                    self._stop.wait(delay)
                    delay = min(delay * 2, 5.0)
                    continue
                delay, failures = 0.5, 0
                log.info("camera opened: %s", device.name)
                while self._alive(gen) and failures < 10:
                    ok, frame = cap.read()
                    if not ok or frame is None:
                        failures += 1
                        self._stop.wait(0.05)
                        continue
                    failures = 0
                    if gen != self._generation:
                        break
                    with self._lock:
                        self._frame, self._frame_t = frame, time.monotonic()
                        self._frame_id += 1
                        self.resolution = f"{frame.shape[1]}x{frame.shape[0]}"
                if failures:
                    log.warning("camera stopped delivering frames")
            except Exception:  # noqa: BLE001 - drivers raise all sorts of things; keep trying
                log.exception("camera error")
                self._stop.wait(delay)
            finally:
                if cap is not None:
                    cap.release()

    def latest(self) -> tuple[int, np.ndarray | None, float]:
        """(frame id, newest frame or None when stale, age in seconds)."""
        now = time.monotonic()
        with self._lock:
            fid, frame, t = self._frame_id, self._frame, self._frame_t
        age = now - t if t else float("inf")
        if age > STUCK_S and now - self._attempt_t > STUCK_S and not self._stop.is_set():
            log.warning("camera driver is stuck; restarting capture")
            self._spawn()
        return fid, (frame if age <= STALE_S else None), age

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            self._frame = None
