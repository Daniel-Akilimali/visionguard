"""The outline subset of the 478-point mesh used for overlays and the landmark-only remote view."""
from __future__ import annotations

from functools import lru_cache


@lru_cache(maxsize=1)
def outline() -> tuple[tuple[int, ...], tuple[tuple[int, int], ...]]:
    """(landmark indices, edges expressed as positions within those indices)."""
    from mediapipe.tasks.python.vision import FaceLandmarksConnections as C

    groups = (C.FACE_LANDMARKS_FACE_OVAL, C.FACE_LANDMARKS_LIPS, C.FACE_LANDMARKS_LEFT_EYE,
              C.FACE_LANDMARKS_RIGHT_EYE, C.FACE_LANDMARKS_LEFT_EYEBROW, C.FACE_LANDMARKS_RIGHT_EYEBROW,
              C.FACE_LANDMARKS_LEFT_IRIS, C.FACE_LANDMARKS_RIGHT_IRIS)
    pairs = [(c.start, c.end) for g in groups for c in g]
    ridge = (168, 6, 197, 195, 5, 4)  # nose bridge
    pairs += list(zip(ridge, ridge[1:]))
    indices = tuple(sorted({i for p in pairs for i in p}))
    position = {idx: n for n, idx in enumerate(indices)}
    return indices, tuple((position[a], position[b]) for a, b in pairs)
