"""Presence state, with prolonged absence and camera loss kept distinct."""
from __future__ import annotations

PRESENT, ABSENT, PROLONGED, DISCONNECTED, UNKNOWN = (
    "present", "absent", "prolonged_absence", "camera_disconnected", "unknown")


class PresenceMonitor:
    def __init__(self, prolonged_after_s: float = 10.0):
        self.prolonged_after_s = prolonged_after_s
        self._absent_since: float | None = None

    def update(self, t: float, camera_ok: bool, face_count: int) -> str:
        if not camera_ok:
            self._absent_since = None  # with no image, absence is unknown, not observed
            return DISCONNECTED
        if face_count:
            self._absent_since = None
            return PRESENT
        if self._absent_since is None:
            self._absent_since = t
        return PROLONGED if t - self._absent_since >= self.prolonged_after_s else ABSENT
