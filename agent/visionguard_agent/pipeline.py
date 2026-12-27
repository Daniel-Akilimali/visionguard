"""Capture -> analyse -> events loop, running on its own thread."""
from __future__ import annotations

import logging
import threading
import time
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timezone

import cv2

from visionguard_shared import EventType, MonitoringProfile

from .camera.capture import Camera
from .events.engine import EventEngine, EventUpdate
from .vision.analyzer import FrameAnalysis, FrameAnalyzer
from .vision.mesh import outline
from .vision.overlay import render

log = logging.getLogger(__name__)

LABELS = {
    EventType.FACE_NOT_DETECTED: "NO FACE VISIBLE",
    EventType.HEAD_TURN_LEFT: "HEAD TURNED LEFT",
    EventType.HEAD_TURN_RIGHT: "HEAD TURNED RIGHT",
    EventType.HEAD_DOWN: "HEAD DOWN",
    EventType.HEAD_UP: "HEAD UP",
    EventType.LOOKING_AWAY: "LOOKING AWAY",
    EventType.MULTIPLE_FACES: "MULTIPLE FACES",
    EventType.PHONE_DETECTED: "PHONE VISIBLE",
    EventType.CAMERA_DISCONNECTED: "CAMERA DISCONNECTED",
}


class MonitoringPipeline:
    def __init__(self, camera: Camera, profile: MonitoringProfile,
                 on_events: Callable[[list[EventUpdate]], None],
                 analyzer_factory: Callable[[MonitoringProfile], FrameAnalyzer] = FrameAnalyzer):
        self.camera, self.profile = camera, profile
        self._on_events, self._factory = on_events, analyzer_factory
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._engine: EventEngine | None = None
        self._analyzer: FrameAnalyzer | None = None
        self._last: FrameAnalysis | None = None
        self._counts: Counter = Counter()
        self._fps = 0.0
        self._cost_ms = 0.0
        self._viewers = 0
        self._jpeg: tuple[int, bytes] = (0, b"")
        self._thread = threading.Thread(target=self._run, name="pipeline", daemon=True)
        self.error: str | None = None

    # -- lifecycle ----------------------------------------------------------
    def start(self) -> None:
        self.camera.start()
        self._thread.start()

    def stop(self) -> None:
        self.end_session()
        self._stop.set()
        self.camera.stop()
        if self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=5)

    def begin_session(self, session_id: str, profile: MonitoringProfile) -> None:
        with self._lock:
            self.profile = profile
            if self._analyzer:
                self._analyzer.configure(profile)
            self._counts.clear()
            self._engine = EventEngine(profile, session_id)

    def end_session(self) -> None:
        with self._lock:
            engine, self._engine = self._engine, None
            if engine:
                self._publish(engine.finish(time.monotonic(), datetime.now(timezone.utc)))

    def recalibrate(self) -> None:
        with self._lock:
            if self._analyzer:
                self._analyzer.calibrator.restart()

    # -- loop ---------------------------------------------------------------
    def _run(self) -> None:
        try:
            self._analyzer = self._factory(self.profile)
        except Exception as exc:  # noqa: BLE001
            log.exception("vision engine failed to start")
            self.error = f"Vision engine failed to start: {exc}"
            return
        last_id = -1
        last_t = opened_at = due = time.monotonic()
        while not self._stop.is_set():
            began = time.monotonic()
            fid, frame, _ = self.camera.latest()
            # Give the camera time to open before calling it disconnected.
            if frame is None and last_id < 0 and began - opened_at < 8:
                self._stop.wait(0.1)
                continue
            if frame is not None and fid == last_id:
                self._stop.wait(0.005)
                continue
            try:
                with self._lock:
                    if frame is None:
                        analysis = self._analyzer.camera_lost(began)
                    else:
                        analysis = self._analyzer.analyze(frame, began)
                        last_id = fid
                    self._last = analysis
                    if self._engine:
                        self._publish(self._engine.update(analysis.observation))
                if self._viewers > 0 and frame is not None:
                    self._encode(analysis)
                self.error = None
            except Exception as exc:  # noqa: BLE001 - one bad frame must not end monitoring
                log.exception("frame processing failed")
                self.error = str(exc)
                self._stop.wait(0.2)
            now = time.monotonic()
            self._cost_ms += 0.1 * ((now - began) * 1000 - self._cost_ms)
            # Fixed schedule, so timer rounding does not accumulate; never tries to catch up after a stall.
            due = max(due + 1 / self.profile.target_fps, now)
            self._stop.wait(due - now)
            end = time.monotonic()
            self._fps += 0.1 * (1 / max(end - last_t, 1e-3) - self._fps)
            last_t = end
        self._analyzer.close()

    def _publish(self, updates: list[EventUpdate]) -> None:
        for u in updates:
            if u.change == "opened":
                self._counts[u.event.severity.value] += 1
        if updates:
            self._on_events(updates)

    # -- status -------------------------------------------------------------
    def _status(self) -> tuple[str, str]:
        """(text, colour) for the ongoing situation; an unconfirmed behaviour is shown before it is an event."""
        a, e = self._last, self._engine
        if a is None:
            return "STARTING CAMERA", "yellow"
        if not a.observation.camera_ok:
            return "CAMERA DISCONNECTED", "red"
        if a.observation.calibrating:
            return "CALIBRATING - LOOK AT THE SCREEN", "green"
        if e is None:
            return ("PREVIEW - FACE FOUND", "green") if a.observation.face_count else ("PREVIEW - NO FACE", "yellow")
        pending = e.pending
        if pending is None:
            return "STATUS: NORMAL", "green"
        type_, _, raised = pending
        if not raised:
            return f"OBSERVING: {LABELS[type_]}", "yellow"
        severity = e.active_severity.value
        return f"{'ALERT' if severity == 'red' else 'NOTICE'}: {LABELS[type_]}", severity

    def telemetry(self) -> dict:
        with self._lock:
            a, e = self._last, self._engine
            text, color = self._status()
            data = {
                "status": text, "severity": color, "level": round(e.level, 2) if e else 0.0,
                "fps": round(self._fps, 1), "frame_ms": round(self._cost_ms, 1),
                "camera": {"name": self.camera.device.name, "resolution": self.camera.resolution,
                           "connected": bool(a and a.observation.camera_ok)},
                "counts": {k: self._counts.get(k, 0) for k in ("green", "yellow", "red")},
                "faces": 0, "phones": 0, "head": "unknown", "gaze": "unknown", "presence": "unknown", "lighting": "unknown",
                "pose": None, "gaze_xy": None, "calibrating": False,
                "error": self.error or (self._analyzer.problem if self._analyzer else None),
            }
            if a is None:
                return data
            o = a.observation
            data |= {"faces": o.face_count, "phones": len(a.phones), "head": a.head, "gaze": a.gaze, "presence": a.presence,
                     "lighting": a.lighting, "calibrating": o.calibrating}
            if o.pose:
                data["pose"] = [round(o.pose.yaw, 1), round(o.pose.pitch, 1), round(o.pose.roll, 1)]
            if o.gaze:
                data["gaze_xy"] = [round(o.gaze.x, 2), round(o.gaze.y, 2)]
            if a.frame is not None:
                h, w = a.frame.shape[:2]
                data["aspect"] = round(w / h, 3)
                data["boxes"] = [[round(b[0] / w, 3), round(b[1] / h, 3), round(b[2] / w, 3), round(b[3] / h, 3)]
                                 for b in (f.box for f in a.faces)]
                data["phone_boxes"] = [[round(min(max(v, 0), 1), 3) for v in p.box] for p in a.phones]
                if a.primary is not None and self.profile.share_landmarks:
                    pts = a.primary.points[list(outline()[0])] / (w, h) * 1000
                    data["landmarks"] = pts.round().astype(int).ravel().tolist()
            return data

    # -- preview ------------------------------------------------------------
    def add_viewer(self) -> None:
        with self._lock:
            self._viewers += 1

    def remove_viewer(self) -> None:
        with self._lock:
            self._viewers -= 1

    def jpeg(self) -> tuple[int, bytes]:
        return self._jpeg

    def _encode(self, a: FrameAnalysis) -> None:
        text, color = self._status()
        img = render(a, severity=color, status=text, level=self._engine.level if self._engine else 0,
                     events=self._counts["yellow"] + self._counts["red"], recording=self._engine is not None)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
        if ok:
            self._jpeg = (self._jpeg[0] + 1, buf.tobytes())
