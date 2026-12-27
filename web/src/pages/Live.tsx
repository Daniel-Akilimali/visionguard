import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Camera, ScanFace, Square } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { eventLength, EventDrawer } from "../components/events";
import { LandmarkView } from "../components/LandmarkView";
import { Button, cx, Empty, Field, Loading, PageHead, Panel, Problem, SeverityTag, StateTag, useToast } from "../components/ui";
import { api, query } from "../lib/api";
import { useAuth } from "../lib/auth";
import { clock, EVENT_NAMES, seconds, sessionName, time } from "../lib/format";
import { useLive, useLiveMessages } from "../lib/live";
import type { Device, MonitorEvent, Page, Profile, Session, Telemetry } from "../lib/types";

export default function Live() {
  const [params, setParams] = useSearchParams(), { can } = useAuth();
  const open = useQuery({ queryKey: ["sessions", "open"], queryFn: () => api.get<Page<Session>>("/api/sessions?state=open&size=100") });
  const [creating, setCreating] = useState(false);
  if (open.error) return <Problem error={open.error} retry={open.refetch} />;
  if (!open.data) return <Loading />;
  const items = open.data.items, current = items.find((s) => s.id === params.get("session")) ?? items[0];
  const pick = (id: string) => { setCreating(false); setParams({ session: id }, { replace: true }); };
  const showForm = can("sessions.manage") && (creating || !current);
  return <>
    <PageHead title="Live monitoring">
      {items.length > 1 && <select aria-label="Session" className="control w-auto" value={current.id} onChange={(e) => pick(e.target.value)}>{items.map((s) => <option key={s.id} value={s.id}>{sessionName(s)} ({s.device_name})</option>)}</select>}
      {can("sessions.manage") && current && <Button onClick={() => setCreating(!creating)}>{creating ? "Back to session" : "New session"}</Button>}
    </PageHead>
    {showForm ? <RequestForm onCreated={pick} /> : current ? <Stage key={current.id} session={current} /> : <Panel><Empty title="No live session">Sessions appear here when an operator starts one.</Empty></Panel>}
  </>;
}

function RequestForm({ onCreated }: { onCreated: (id: string) => void }) {
  const client = useQueryClient();
  const devices = useQuery({ queryKey: ["devices"], queryFn: () => api.get<Device[]>("/api/devices") }), profiles = useQuery({ queryKey: ["profiles"], queryFn: () => api.get<Profile[]>("/api/profiles") });
  const create = useMutation({ mutationFn: (b: object) => api.post<Session>("/api/sessions", b), onSuccess: async (s) => { await client.invalidateQueries({ queryKey: ["sessions"] }); onCreated(s.id); } });
  const online = devices.data?.filter((d) => d.online) ?? [];
  if (!devices.data || !profiles.data) return <Loading />;
  const submit = (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); create.mutate(Object.fromEntries(new FormData(e.currentTarget))); };
  return <Panel title="Request a session" className="max-w-2xl">
    {!online.length ? <Empty title="No device is online">{devices.data.length ? "Start the VisionGuard Agent on the computer you want to monitor." : <>Pair a computer first, under <Link className="text-signal hover:underline" to="/devices">Devices</Link>.</>}</Empty> :
      <form className="grid gap-4 sm:grid-cols-2" onSubmit={submit}>
        <Field label="Device"><select name="device_id" className="control">{online.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></Field>
        <Field label="Monitoring profile"><select name="profile_id" className="control">{profiles.data.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
        <Field label="Session title"><input name="title" className="control" maxLength={200} /></Field>
        <Field label="Person or reference" hint="Used to compare sessions over time"><input name="subject_label" className="control" maxLength={200} /></Field>
        <p className="text-mute sm:col-span-2">The person at the device sees this request and must agree before the camera turns on.</p>
        {create.error && <p role="alert" className="text-high sm:col-span-2">{create.error.message}</p>}
        <Button type="submit" kind="primary" busy={create.isPending} className="justify-self-start">Send request</Button>
      </form>}
  </Panel>;
}

function Stage({ session: s }: { session: Session }) {
  const { watch } = useLive(), { can } = useAuth(), toast = useToast(), client = useQueryClient();
  const [t, setT] = useState<Telemetry | null>(null), [seen, setSeen] = useState(0), [, tick] = useState(0), [open, setOpen] = useState<string>();
  const [view, setView] = useState<"camera" | "outline">(can("sessions.manage") ? "camera" : "outline"), [src, setSrc] = useState<string>(), [ready, setReady] = useState(false);
  const active = s.state === "active";
  const events = useQuery({ queryKey: ["events", "live", s.id], queryFn: () => api.get<Page<MonitorEvent>>(`/api/events${query({ session_id: s.id, size: 60 })}`) });
  const stop = useMutation({ mutationFn: () => api.post(`/api/sessions/${s.id}/stop`), onSuccess: () => client.invalidateQueries({ queryKey: ["sessions"] }), onError: (e) => toast(e.message, "red") });
  useEffect(() => { watch(s.id); return () => watch(null); }, [s.id, watch]);
  useEffect(() => { const i = setInterval(() => tick((n) => n + 1), 1000); return () => clearInterval(i); }, []);
  useLiveMessages((m) => { if (m.type === "telemetry" && m.session_id === s.id) { setT(m.data); setSeen(Date.now()); } });
  // Video never passes through the server. It is read straight from the agent, which only works on the same computer.
  const connectCamera = useCallback(async () => {
    setReady(false);
    try { setSrc(`http://127.0.0.1:8765/preview.mjpg?token=${(await api.post<{ token: string }>(`/api/sessions/${s.id}/preview`)).token}`); } catch { setView("outline"); }
  }, [s.id]);
  useEffect(() => { if (active && view === "camera") connectCamera(); else { setSrc(undefined); setReady(false); } }, [active, view, connectCamera]);

  const fresh = t !== null && Date.now() - seen < 4000, live = active && fresh ? t : null, sev = live?.severity ?? "green";
  const color = !live ? "var(--color-line)" : { green: "var(--color-ok)", yellow: "var(--color-warn)", red: "var(--color-high)" }[sev];
  const status = !active ? "Waiting for the person to agree on the device" : !s.device_online ? "Device offline. Events are kept there and arrive when it reconnects" : live ? live.status.toLowerCase().replace(/^./, (c) => c.toUpperCase()) : "Waiting for live data";
  const Read = ({ label, value }: { label: string; value: string | number }) => <div className="px-4 py-3"><dt className="text-[13px] text-mute">{label}</dt><dd className="truncate text-lg font-semibold first-letter:uppercase">{value}</dd></div>;
  return <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_360px]">
    <div className="grid content-start gap-4">
      <div className="brackets relative p-3 transition-colors" style={{ "--bracket": color } as React.CSSProperties}>
        <div className="relative grid aspect-4/3 max-h-[68dvh] w-full place-items-center overflow-hidden bg-abyss">
          {active ? <>
            {(view === "outline" || !ready) && <LandmarkView data={live} />}
            {view === "camera" && src && <img src={src} alt="Live camera with detection overlay" onLoad={() => setReady(true)} onError={() => { setView("outline"); if (!ready) toast("Camera view works only on the monitored computer. Showing the face outline instead"); }} className={cx("absolute inset-0 size-full object-contain", !ready && "opacity-0")} />}
            {!ready && (!live || !live.faces) && <p className="absolute text-mute">{live ? "No face visible" : status}</p>}</> : <Empty title="Request sent">{status}.</Empty>}
          {live && !ready && <div className="absolute bottom-4 right-4 top-4 flex w-1.5 items-end bg-line/70" role="meter" aria-label="Recent observation level" aria-valuemin={0} aria-valuemax={1} aria-valuenow={live.level}><i className={cx("block w-full transition-[height]", live.level < 0.35 ? "bg-ok" : live.level < 0.75 ? "bg-warn" : "bg-high")} style={{ height: `${live.level * 100}%` }} /></div>}
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3"><p role="status" className="flex items-center gap-2 text-lg font-medium">{live && <SeverityTag value={sev} iconOnly />}{status}</p>
        {active && can("sessions.manage") && <div className="flex" role="group" aria-label="View"><Button kind="quiet" aria-pressed={view === "camera"} className={cx(view === "camera" && "bg-raised text-ink")} onClick={() => setView("camera")}><Camera size={16} />Camera</Button><Button kind="quiet" aria-pressed={view === "outline"} className={cx(view === "outline" && "bg-raised text-ink")} onClick={() => setView("outline")}><ScanFace size={16} />Outline</Button></div>}</div>
      <dl className="grid grid-cols-2 divide-line rounded-lg border border-line bg-panel sm:grid-cols-3 sm:divide-x lg:grid-cols-6">
        <Read label="Head" value={live?.head ?? "–"} /><Read label="Eyes (estimate)" value={live?.gaze ?? "–"} /><Read label="Faces" value={live?.faces ?? "–"} /><Read label="Phone" value={live ? (live.phones ? "Visible" : "None seen") : "–"} /><Read label="Lighting" value={live?.lighting ?? "–"} /><Read label="Camera" value={live ? (live.camera.connected ? `${live.fps.toFixed(0)} fps` : "Lost") : "–"} />
      </dl>
      {live?.pose && <p className="text-sm text-mute">Left/right {live.pose[0].toFixed(0)}°, up/down {live.pose[1].toFixed(0)}°, tilt {live.pose[2].toFixed(0)}°. {live.camera.name} {live.camera.resolution}</p>}
    </div>
    <div className="grid content-start gap-5">
      <Panel title={sessionName(s)} action={<StateTag value={s.state} />}>
        <p className="text-4xl font-semibold tracking-tight" aria-label="Monitoring duration">{clock(seconds(s))}</p>
        <dl className="mt-4 grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-sm"><dt className="text-mute">Device</dt><dd className="truncate">{s.device_name}</dd>{s.subject_label && <><dt className="text-mute">Person</dt><dd className="truncate">{s.subject_label}</dd></>}<dt className="text-mute">Profile</dt><dd className="truncate">{s.profile_name}</dd></dl>
        <div className="mt-4 flex gap-8 border-t border-line pt-4"><div><p className="text-2xl font-semibold text-warn">{s.counts.yellow ?? 0}</p><p className="text-sm text-mute">Notices</p></div><div><p className="text-2xl font-semibold text-high">{s.counts.red ?? 0}</p><p className="text-sm text-mute">High priority</p></div></div>
        {can("sessions.manage") && <Button kind="danger" className="mt-5 w-full" busy={stop.isPending} disabled={s.stop_requested} onClick={() => stop.mutate()}><Square size={14} />{s.stop_requested ? "Stopping" : active ? "Stop session" : "Cancel request"}</Button>}
      </Panel>
      <Panel title="Timeline" flush>{events.data?.items.length ? <ol className="max-h-[46dvh] overflow-y-auto px-5 pb-4 pt-2">{events.data.items.map((e) => <li key={e.id} className="border-t border-line/70 first:border-0"><button type="button" onClick={() => setOpen(e.id)} className="grid w-full grid-cols-[auto_1fr_auto] items-center gap-3 py-2.5 text-left hover:text-signal"><SeverityTag value={e.severity} iconOnly /><span><span className="block">{EVENT_NAMES[e.type]}</span><span className="text-[13px] text-mute">{eventLength(e)}</span></span><time className="text-[13px] text-mute">{time(e.started_at)}</time></button></li>)}</ol> : <Empty title="Nothing observed yet" />}</Panel>
      <p className="text-[13px] text-mute">Events are visual observations. They do not show intent and need a person to interpret them.</p>
    </div>
    {open && <EventDrawer id={open} onClose={() => setOpen(undefined)} />}
  </div>;
}
