import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, cx, Dialog, Field, Loading, PageHead, Panel, Problem, Table, useToast } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { EVENT_NAMES, SEVERITY_NAMES } from "../lib/format";
import type { Profile, ProfileConfig, Rule } from "../lib/types";

type Draft = Pick<Profile, "name" | "description" | "config"> & { id?: string };
export default function Profiles() {
  const { can } = useAuth(), manage = can("profiles.manage"), client = useQueryClient();
  const { data, error, refetch } = useQuery({ queryKey: ["profiles"], queryFn: () => api.get<Profile[]>("/api/profiles") });
  const [picked, setPicked] = useState<string>(), [draft, setDraft] = useState<Draft>();
  if (error) return <Problem error={error} retry={refetch} />;
  if (!data) return <Loading />;
  const current = data.find((p) => p.id === picked) ?? data[0], shown = draft ?? current;
  const add = async () => setDraft({ name: "New profile", description: "", config: await client.fetchQuery({ queryKey: ["template"], queryFn: () => api.get<ProfileConfig>("/api/profiles/template") }) });
  return <>
    <PageHead title="Monitoring profiles" sub="A profile decides what is observed and when it becomes an event. Changes apply to sessions started afterwards.">{manage && <Button kind="primary" onClick={add}>New profile</Button>}</PageHead>
    <div className="grid gap-5 lg:grid-cols-[240px_minmax(0,1fr)]">
      <ul className="grid content-start gap-1">{data.map((p) => <li key={p.id}><button type="button" onClick={() => { setPicked(p.id); setDraft(undefined); }} className={cx("w-full rounded-md px-3 py-2.5 text-left", !draft && p.id === current.id ? "bg-raised" : "hover:bg-raised/60")}><span className="block font-medium">{p.name}</span>{p.is_default && <span className="text-[13px] text-signal">Default</span>}</button></li>)}{draft && <li className="rounded-md bg-raised px-3 py-2.5 font-medium">{draft.name || "New profile"}</li>}</ul>
      <Editor key={shown.id ?? "new"} initial={shown} isDefault={!draft && current.is_default} readOnly={!manage} onSaved={(p) => { setDraft(undefined); setPicked(p?.id); client.invalidateQueries({ queryKey: ["profiles"] }); }} onDuplicate={() => setDraft({ name: `${current.name} copy`, description: current.description, config: structuredClone(current.config) })} />
    </div>
  </>;
}
const MODULES: [keyof ProfileConfig["modules"], string, string][] = [["presence", "Presence", "Face visible or missing"], ["head_pose", "Head direction", "Left, right, up, down"], ["gaze", "Gaze", "Approximate eye direction"], ["multiple_faces", "Number of faces", "More than one person visible"], ["phone", "Mobile phone", "Phone in the hands or in view"]];

function Editor({ initial, isDefault, readOnly, onSaved, onDuplicate }: { initial: Draft; isDefault: boolean; readOnly: boolean; onSaved: (p?: Profile) => void; onDuplicate: () => void }) {
  const [d, setD] = useState<Draft>(() => structuredClone(initial)), [confirm, setConfirm] = useState(false), toast = useToast();
  const c = d.config, edit = (fn: (c: ProfileConfig) => void) => setD((o) => { const n = structuredClone(o); fn(n.config); return n; });
  const ok = (text: string) => (p?: Profile) => { toast(text); onSaved(p); }, fail = (e: Error) => toast(e.message, "red");
  const save = useMutation({ mutationFn: () => { const b = { name: d.name, description: d.description, config: d.config }; return d.id ? api.put<Profile>(`/api/profiles/${d.id}`, b) : api.post<Profile>("/api/profiles", b); }, onSuccess: ok("Profile saved"), onError: fail });
  const makeDefault = useMutation({ mutationFn: () => api.post<Profile>(`/api/profiles/${d.id}/default`), onSuccess: ok("Default profile changed"), onError: fail });
  const remove = useMutation({ mutationFn: () => api.del(`/api/profiles/${d.id}`), onSuccess: () => ok("Profile deleted")(), onError: fail });
  const Num = (label: string, value: number, set: (n: number) => void, min: number, max: number, step: number, hint?: string) => <Field label={label} hint={hint}><input type="number" required className="control" {...{ min, max, step }} value={Number.isNaN(value) ? "" : value} onChange={(e) => set(e.target.valueAsNumber)} /></Field>;
  const cell = (name: string, label: string, value: number | null, set: (n: number | null) => void, max: number, optional?: boolean) => <input type="number" aria-label={`${label} for ${EVENT_NAMES[name]}`} className="control w-24 px-2 py-1.5" min={0} max={max} step={0.5} required={!optional} placeholder={optional ? "Never" : ""} value={value === null || Number.isNaN(value) ? "" : value} onChange={(e) => set(e.target.value === "" ? (optional ? null : NaN) : e.target.valueAsNumber)} />;
  const th = c.thresholds;
  return <form className="min-w-0" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}><fieldset disabled={readOnly} className="grid min-w-0 gap-5">
    <Panel><div className="grid gap-4 sm:grid-cols-2"><Field label="Name"><input className="control" required maxLength={120} value={d.name} onChange={(e) => setD({ ...d, name: e.target.value })} /></Field><Field label="Description"><input className="control" maxLength={500} value={d.description} onChange={(e) => setD({ ...d, description: e.target.value })} /></Field></div></Panel>
    <Panel title="What is observed"><div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{MODULES.map(([k, name, hint]) => <label key={k} className="flex gap-3"><input type="checkbox" className="mt-1.5 accent-signal" checked={c.modules[k]} onChange={(e) => edit((x) => { x.modules[k] = e.target.checked; })} /><span>{name}<span className="block text-[13px] text-mute">{hint}</span></span></label>)}</div></Panel>
    <Panel title="Sensitivity"><div className="grid gap-6">
      <label className="block"><span className="flex justify-between text-sm text-soft"><span>Overall sensitivity</span><span>{c.sensitivity.toFixed(1)}×</span></span><input type="range" min={0.5} max={2} step={0.1} className="mt-2 w-full accent-signal" value={c.sensitivity} onChange={(e) => edit((x) => { x.sensitivity = e.target.valueAsNumber; })} /><span className="flex justify-between text-[13px] text-mute"><span>Only large movements</span><span>Small movements too</span></span></label>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {Num("Head turn (degrees)", th.head_yaw_deg, (n) => edit((x) => { x.thresholds.head_yaw_deg = n; }), 5, 80, 1)}{Num("Head up (degrees)", th.head_up_deg, (n) => edit((x) => { x.thresholds.head_up_deg = n; }), 5, 60, 1)}{Num("Head down (degrees)", th.head_down_deg, (n) => edit((x) => { x.thresholds.head_down_deg = n; }), 5, 60, 1)}{Num("Faces that raise an event", th.multiple_faces_min, (n) => edit((x) => { x.thresholds.multiple_faces_min = n; }), 2, 4, 1)}{Num("Phone certainty", th.phone_confidence, (n) => edit((x) => { x.thresholds.phone_confidence = n; }), 0.2, 0.95, 0.05, "Lower finds more, with more false alarms")}
        {Num("Gaze sideways", th.gaze_horizontal, (n) => edit((x) => { x.thresholds.gaze_horizontal = n; }), 0.05, 1, 0.01, "Share of half the eye width")}{Num("Gaze up or down", th.gaze_vertical, (n) => edit((x) => { x.thresholds.gaze_vertical = n; }), 0.03, 1, 0.01, "Share of half the eye width")}{Num("Calibration (seconds)", c.calibration_s, (n) => edit((x) => { x.calibration_s = n; }), 0, 15, 0.5, "Learns the neutral position")}{Num("Analysed frames per second", c.target_fps, (n) => edit((x) => { x.target_fps = n; }), 4, 30, 1, "Lower uses less processor")}
        {Num("Smoothing", c.smoothing, (n) => edit((x) => { x.smoothing = n; }), 0, 1, 0.1, "0 reacts fastest, 1 is steadiest")}{Num("Ignore gaps under (seconds)", c.release_s, (n) => edit((x) => { x.release_s = n; }), 0.1, 10, 0.1)}
      </div>
      <label className="flex gap-3"><input type="checkbox" className="mt-1.5 accent-signal" checked={c.share_landmarks} onChange={(e) => edit((x) => { x.share_landmarks = e.target.checked; })} /><span>Show a face outline in remote live view<span className="block text-[13px] text-mute">Sends facial point positions while somebody watches. They are not stored. Camera images are never sent.</span></span></label></div></Panel>
    <Panel title="When it becomes an event" flush><div className="pt-2"><Table head={["Event", "Severity", "Lasts at least (s)", "Merge repeats within (s)", "High priority after (s)"]}>{Object.keys(EVENT_NAMES).map((k) => { const r = c.rules[k], set = (p: Partial<Rule>) => edit((x) => { Object.assign(x.rules[k], p); }); return <tr key={k} className={cx(!r.enabled && "opacity-55")}><td><label className="flex items-center gap-3 whitespace-nowrap"><input type="checkbox" className="accent-signal" checked={r.enabled} onChange={(e) => set({ enabled: e.target.checked })} />{EVENT_NAMES[k]}</label></td>
      <td><select aria-label={`Severity for ${EVENT_NAMES[k]}`} className="control w-auto py-1.5" value={r.severity} onChange={(e) => set({ severity: e.target.value as Rule["severity"] })}>{Object.entries(SEVERITY_NAMES).map(([v, n]) => <option key={v} value={v}>{n}</option>)}</select></td>
      <td>{cell(k, "Minimum duration", r.min_duration_s, (n) => set({ min_duration_s: n! }), 600)}</td><td>{cell(k, "Merge window", r.cooldown_s, (n) => set({ cooldown_s: n! }), 600)}</td><td>{cell(k, "Escalation time", r.escalate_after_s, (n) => set({ escalate_after_s: n }), 3600, true)}</td></tr>; })}</Table></div></Panel>
    </fieldset>
    {!readOnly && <div className="sticky bottom-0 mt-5 flex flex-wrap items-center gap-2 border-t border-line bg-navy py-4"><Button type="submit" kind="primary" busy={save.isPending}>Save profile</Button>{d.id ? <><Button onClick={onDuplicate}>Duplicate</Button>{!isDefault && <><Button busy={makeDefault.isPending} onClick={() => makeDefault.mutate()}>Make default</Button><Button kind="danger" className="ml-auto" onClick={() => setConfirm(true)}>Delete</Button></>}</> : <Button kind="quiet" onClick={() => onSaved()}>Discard</Button>}</div>}
    {confirm && <Dialog title={`Delete ${d.name}?`} onClose={() => setConfirm(false)}><p className="text-soft">Past sessions keep a copy of the settings they used.</p><div className="mt-5 flex justify-end gap-2"><Button onClick={() => setConfirm(false)}>Keep profile</Button><Button kind="danger" busy={remove.isPending} onClick={() => remove.mutate()}>Delete profile</Button></div></Dialog>}
  </form>;
}
