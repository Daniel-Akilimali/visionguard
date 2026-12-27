"""Camera discovery with human-readable names."""
from __future__ import annotations

import sys
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class CameraDevice:
    index: int
    name: str

    def as_dict(self) -> dict:
        return asdict(self)


def list_cameras() -> list[CameraDevice]:
    if sys.platform == "win32":
        return _windows()
    if sys.platform.startswith("linux"):
        return _linux()
    return _probe()


def _windows() -> list[CameraDevice]:
    import comtypes

    comtypes.CoInitialize()  # may run on any worker thread
    try:
        from pygrabber.dshow_graph import FilterGraph

        return [CameraDevice(i, n) for i, n in enumerate(FilterGraph().get_input_devices())]
    except Exception:  # noqa: BLE001 - DirectShow raises when the device category is empty
        return []
    finally:
        comtypes.CoUninitialize()


def _linux(root: Path = Path("/sys/class/video4linux")) -> list[CameraDevice]:
    found = []
    for node in sorted(root.glob("video*"), key=lambda p: int(p.name[5:])):
        try:
            if (node / "index").read_text().strip() != "0":
                continue  # metadata nodes of the same physical camera
            found.append(CameraDevice(int(node.name[5:]), (node / "name").read_text().strip()))
        except OSError:
            continue
    return found


def _probe(limit: int = 4) -> list[CameraDevice]:
    import cv2

    found = []
    for i in range(limit):
        cap = cv2.VideoCapture(i)
        if cap.isOpened():
            found.append(CameraDevice(i, f"Camera {i}"))
        cap.release()
    return found


def resolve(cameras: list[CameraDevice], index: int | None, name: str | None) -> CameraDevice | None:
    """Prefer the same device by name: indexes shift when cameras are plugged in or out."""
    for match in (lambda c: c.name == name and c.index == index, lambda c: c.name == name):
        for c in cameras:
            if match(c):
                return c
    if name is None:
        return next((c for c in cameras if c.index == index), cameras[0] if cameras else None)
    return None
