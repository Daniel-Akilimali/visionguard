import { useEffect, useRef } from "react";
import { FACE_EDGES } from "../lib/faceMesh";
import type { Telemetry } from "../lib/types";

const COLOR = { green: "#4ad676", yellow: "#f5ac24", red: "#ff7070" };
/** Draws the face from landmark positions only: no camera image is involved. */
export function LandmarkView({ data }: { data: Telemetry | null }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = ref.current!, g = c.getContext("2d")!, aspect = data?.aspect ?? 4 / 3;
    const w = (c.width = 1200), h = (c.height = Math.round(1200 / aspect));
    g.clearRect(0, 0, w, h);
    if (!data) return;
    data.boxes?.forEach(([x0, y0, x1, y1], i) => {
      const mx = (x1 - x0) * 0.14, my = (y1 - y0) * 0.14, a = (x0 - mx) * w, b = (y0 - my * 1.5) * h, d = (x1 + mx) * w, e = (y1 + my) * h, n = (d - a) / 5;
      g.strokeStyle = i ? COLOR.red : COLOR[data.severity]; g.lineWidth = 4; g.beginPath();
      for (const [x, y, dx, dy] of [[a, b, 1, 1], [d, b, -1, 1], [a, e, 1, -1], [d, e, -1, -1]]) { g.moveTo(x + dx * n, y); g.lineTo(x, y); g.lineTo(x, y + dy * n); }
      g.stroke();
    });
    g.font = "600 30px sans-serif"; g.fillStyle = g.strokeStyle = COLOR.red; g.lineWidth = 5;
    data.phone_boxes?.forEach(([x0, y0, x1, y1]) => { g.strokeRect(x0 * w, y0 * h, (x1 - x0) * w, (y1 - y0) * h); g.fillText("Phone", x0 * w, Math.max(y0 * h - 10, 30)); });
    const p = data.landmarks;
    if (p) {
      g.strokeStyle = "#3ec4d6"; g.lineWidth = 2; g.lineCap = "round"; g.beginPath();
      for (let i = 0; i < FACE_EDGES.length; i += 2) { const s = FACE_EDGES[i] * 2, t = FACE_EDGES[i + 1] * 2; g.moveTo((p[s] / 1000) * w, (p[s + 1] / 1000) * h); g.lineTo((p[t] / 1000) * w, (p[t + 1] / 1000) * h); }
      g.stroke();
    }
  }, [data]);
  return <canvas ref={ref} role="img" aria-label={(data?.faces ? "Outline of the detected face" : "No face detected") + (data?.phones ? ", phone visible" : "")} className="size-full object-contain" />;
}
