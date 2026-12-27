export type Severity = "green" | "yellow" | "red";
export type SessionState = "awaiting_consent" | "active" | "ended" | "declined" | "cancelled" | "interrupted";
export interface Org { id: string; name: string; retention_days: number }
export interface Member { id: string; email: string; name: string; role: string; active: boolean; created_at: string; last_login_at: string | null }
export interface Me extends Member { organisation: Org; permissions: string[] }
export interface Device { id: string; name: string; platform: string; agent_version: string; created_at: string; last_seen_at: string | null; online: boolean; health: { camera_connected: boolean | null; fps: number | null; outbox: number } | null }
export interface Session {
  id: string; device_id: string; device_name: string; state: SessionState; origin: string; title: string; subject_label: string; profile_name: string;
  consent_at: string | null; started_at: string | null; ended_at: string | null; end_reason: string | null; camera_name: string | null; camera_resolution: string | null;
  stop_requested: boolean; created_at: string; device_online: boolean; counts: Partial<Record<Severity, number>>;
}
export interface MonitorEvent {
  id: string; session_id: string; category: string; type: string; severity: Severity; started_at: string; ended_at: string | null; duration_s: number; occurrences: number;
  confidence: number | null; details: Record<string, string | number | boolean | null>; review_status: "unreviewed" | "reviewed"; review_outcome: string | null; reviewed_at: string | null;
  session_title: string; subject_label: string; device_name: string;
}
export interface EventDetail extends MonitorEvent { reviewer_name: string | null; notes: { id: string; author_name: string; body: string; created_at: string }[] }
export interface Page<T> { total: number; items: T[] }
export interface Rule { enabled: boolean; severity: Severity; min_duration_s: number; cooldown_s: number; escalate_after_s: number | null }
export interface ProfileConfig {
  modules: { presence: boolean; head_pose: boolean; gaze: boolean; multiple_faces: boolean; phone: boolean }; sensitivity: number;
  thresholds: { head_yaw_deg: number; head_up_deg: number; head_down_deg: number; gaze_horizontal: number; gaze_vertical: number; multiple_faces_min: number; phone_confidence: number };
  smoothing: number; release_s: number; calibration_s: number; target_fps: number; share_landmarks: boolean; rules: Record<string, Rule>;
}
export interface Profile { id: string; name: string; description: string; is_default: boolean; config: ProfileConfig; updated_at: string }
export interface Telemetry {
  session_id: string; status: string; severity: Severity; level: number; fps: number; frame_ms: number; camera: { name: string; resolution: string | null; connected: boolean };
  counts: Record<Severity, number>; faces: number; phones?: number; phone_boxes?: [number, number, number, number][]; head: string; gaze: string; presence: string; lighting: string; pose: [number, number, number] | null; gaze_xy: [number, number] | null;
  calibrating: boolean; aspect?: number; boxes?: [number, number, number, number][]; landmarks?: number[]; error: string | null;
}
export interface Summary { sessions_total: number; sessions_active: number; devices_total: number; devices_online: number; events_total: number; events_warning: number; events_high: number; events_unreviewed: number }
export interface Totals { sessions: number; hours: number; observations: number; high: number; per_hour: number | null }
export interface Trends { days: number; daily: { date: string; yellow: number; red: number; sessions: number }[]; types: { type: string; count: number }[]; current: Totals; previous: Totals }
export interface Report {
  session: Session; seconds: number; observed: number; warning: number; high: number; reviewed: number; per_hour: number | null; events: MonitorEvent[]; profile: ProfileConfig;
  breakdown: { type: string; count: number; occurrences: number; total_s: number; longest_s: number; high: number }[]; timeline: { offset_s: number; yellow: number; red: number }[];
  comparison: { basis: string | null; median_per_hour?: number | null; sessions: { id: string; title: string; started_at: string; seconds: number; observed: number; per_hour: number | null; current: boolean }[] };
}
export type LiveMessage =
  | { type: "event"; change: "opened" | "escalated" | "updated" | "reviewed"; notify: boolean; event: MonitorEvent }
  | { type: "session"; session: Session } | { type: "device"; device_id: string; online: boolean }
  | { type: "telemetry"; session_id: string; data: Telemetry } | { type: "ready" };
