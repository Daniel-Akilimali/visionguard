"""Draws the live detection overlay on preview frames (BGR)."""
from __future__ import annotations

import math

import cv2
import numpy as np

from .mesh import outline

CYAN, GREEN, AMBER, RED = (214, 196, 62), (118, 214, 74), (36, 172, 250), (84, 84, 244)
INK, PANEL = (238, 232, 226), (34, 22, 12)
COLORS = {"green": GREEN, "yellow": AMBER, "red": RED}
FONT = cv2.FONT_HERSHEY_SIMPLEX


def _text(img, s, org, scale, color, thick=1):
    cv2.putText(img, s, org, FONT, scale, color, thick, cv2.LINE_AA)


def _panel(img, y0, y1, alpha=0.72):
    roi = img[y0:y1]
    cv2.addWeighted(np.full_like(roi, PANEL), alpha, roi, 1 - alpha, 0, dst=roi)


def _brackets(img, box, color):
    x0, y0, x1, y1 = (int(v) for v in box)
    n = max(10, (x1 - x0) // 5)
    for x, y, dx, dy in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
        cv2.line(img, (x, y), (x + dx * n, y), color, 2, cv2.LINE_AA)
        cv2.line(img, (x, y), (x, y + dy * n), color, 2, cv2.LINE_AA)


def render(analysis, *, severity: str, status: str, events: int, level: float, recording: bool) -> np.ndarray:
    img = analysis.frame.copy()
    h, w = img.shape[:2]
    color = COLORS[severity]

    for face in analysis.faces:
        if face is analysis.primary:
            continue
        _brackets(img, face.box, RED)
    for phone in analysis.phones:
        x0, y0, x1, y1 = (int(v * n) for v, n in zip(phone.box, (w, h, w, h)))
        cv2.rectangle(img, (x0, y0), (x1, y1), RED, 2, cv2.LINE_AA)
        _text(img, f"PHONE {phone.score:.0%}", (max(x0, 4), max(y0 - 6, 44)), 0.5, RED, 2)
    face = analysis.primary
    if face is not None:
        idx, edges = outline()
        pts = (face.points[list(idx)] * 8).astype(np.int32)  # 3 fractional bits
        cv2.polylines(img, [pts[list(e)] for e in edges], False, CYAN, 1, cv2.LINE_AA, 3)
        x0, y0, x1, y1 = face.box
        mx, my = (x1 - x0) * 0.14, (y1 - y0) * 0.12
        _brackets(img, (x0 - mx, y0 - my * 1.8, x1 + mx, y1 + my), color)
        pose = analysis.observation.pose
        if pose is not None:
            nose = face.points[4]
            length = (x1 - x0) * 0.7
            tip = (int(nose[0] + math.sin(math.radians(pose.yaw)) * length),
                   int(nose[1] - math.sin(math.radians(pose.pitch)) * length))
            cv2.arrowedLine(img, (int(nose[0]), int(nose[1])), tip, color, 2, cv2.LINE_AA, tipLength=0.2)

    _panel(img, 0, 30)
    cv2.line(img, (0, 30), (w, 30), CYAN, 1)
    _text(img, "VISIONGUARD", (10, 20), 0.48, CYAN, 1)
    if recording:
        cv2.circle(img, (128, 15), 4, RED, -1, cv2.LINE_AA)
        _text(img, "MONITORING", (138, 20), 0.4, INK)
    _text(img, f"FACES {analysis.observation.face_count}   EVENTS {events}", (w - 175, 20), 0.42, INK)

    bx, by0, by1 = w - 16, 44, h - 62
    cv2.rectangle(img, (bx, by0), (bx + 7, by1), (120, 110, 100), 1)
    fill = int((by1 - by0 - 2) * level)
    if fill > 0:
        meter = GREEN if level < 0.35 else AMBER if level < 0.75 else RED
        cv2.rectangle(img, (bx + 1, by1 - 1 - fill), (bx + 6, by1 - 1), meter, -1)

    _panel(img, h - 50, h)
    cv2.line(img, (0, h - 50), (w, h - 50), CYAN, 1)
    _text(img, status, (10, h - 28), 0.55, color, 2)
    obs = analysis.observation
    if obs.pose:
        line = f"yaw {obs.pose.yaw:+.0f}  pitch {obs.pose.pitch:+.0f}  roll {obs.pose.roll:+.0f}"
        if obs.gaze:
            line += f"   gaze {obs.gaze.x:+.2f} {obs.gaze.y:+.2f}"
        _text(img, line, (10, h - 9), 0.4, INK)
    return img
