export const EVENT_NAMES: Record<string, string> = {
  FACE_DETECTED: "Face detected", FACE_NOT_DETECTED: "Face not visible", HEAD_TURN_LEFT: "Head turned left", HEAD_TURN_RIGHT: "Head turned right",
  HEAD_DOWN: "Head down", HEAD_UP: "Head up", LOOKING_AWAY: "Looking away", MULTIPLE_FACES: "Multiple faces", PHONE_DETECTED: "Phone visible",
  CAMERA_DISCONNECTED: "Camera disconnected", MONITORING_INTERRUPTED: "Monitoring interrupted",
};
export const CATEGORY_NAMES: Record<string, string> = { presence: "Presence", head_pose: "Head direction", gaze: "Gaze", multiple_faces: "Number of faces", phone: "Mobile phone", system: "Camera and system" };
export const SEVERITY_NAMES: Record<string, string> = { green: "Normal", yellow: "Notice", red: "High priority" };
export const OUTCOME_NAMES: Record<string, string> = { no_concern: "No concern", follow_up: "Follow up", inconclusive: "Inconclusive" };
export const STATE_NAMES: Record<string, string> = { awaiting_consent: "Waiting for consent", active: "Live", ended: "Ended", declined: "Declined", cancelled: "Cancelled", interrupted: "Interrupted" };
export const ROLE_NAMES: Record<string, string> = { admin: "Administrator", operator: "Operator", reviewer: "Reviewer", viewer: "Viewer" };
export const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
const dt = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const tm = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
export const dateTime = (s: string | null | undefined) => (s ? dt.format(new Date(s)) : "–");
export const time = (s: string) => tm.format(new Date(s));
export function duration(seconds: number): string {
  if (seconds < 60) return `${seconds < 10 ? seconds.toFixed(1) : Math.round(seconds)} s`;
  const s = Math.round(seconds), h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  return h ? `${h} h ${m} min` : `${m} min ${s % 60} s`;
}
export function clock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  return [Math.floor(s / 3600), Math.floor(s / 60) % 60, s % 60].map((n) => String(n).padStart(2, "0")).join(":");
}
export function ago(s: string | null): string {
  if (!s) return "never";
  const sec = (Date.now() - new Date(s).getTime()) / 1000;
  if (sec < 60) return "just now";
  if (sec < 3600) return `${Math.floor(sec / 60)} min ago`;
  if (sec < 86400) return `${Math.floor(sec / 3600)} h ago`;
  return dateTime(s);
}
export const seconds = (s: { started_at: string | null; ended_at: string | null }) => s.started_at ? ((s.ended_at ? new Date(s.ended_at).getTime() : Date.now()) - new Date(s.started_at).getTime()) / 1000 : 0;
export const sessionName = (s: { title: string; subject_label: string; device_name?: string }) => s.title || s.subject_label || `Session on ${s.device_name ?? "device"}`;
