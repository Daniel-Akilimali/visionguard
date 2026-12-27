import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2 } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { CATEGORY_NAMES, dateTime, duration, EVENT_NAMES, OUTCOME_NAMES, sessionName, time } from "../lib/format";
import type { EventDetail, MonitorEvent } from "../lib/types";
import { Button, Dialog, Field, Loading, Problem, SeverityTag, Table, useToast } from "./ui";

export const Review = ({ e }: { e: MonitorEvent }) => e.review_status === "reviewed"
  ? <span className="inline-flex items-center gap-1.5 whitespace-nowrap text-soft"><CheckCircle2 size={15} className="text-ok" />{e.review_outcome ? OUTCOME_NAMES[e.review_outcome] : "Reviewed"}</span>
  : <span className="text-mute">{e.severity === "green" ? "–" : "Unreviewed"}</span>;
export const eventLength = (e: MonitorEvent) => e.type === "FACE_DETECTED" ? "–" : e.ended_at ? duration(e.duration_s) : "Ongoing";

export function EventTable({ events, onOpen, showSession, selection }: { events: MonitorEvent[]; onOpen: (id: string) => void; showSession?: boolean; selection?: { ids: Set<string>; toggle: (id: string) => void; all: () => void } }) {
  const head: ReactNode[] = ["Event", "Severity", "Started", "Duration", ...(showSession ? ["Session"] : []), "Human review"];
  if (selection) head.unshift(<input type="checkbox" aria-label="Select all on this page" className="accent-signal" checked={events.length > 0 && events.every((e) => selection.ids.has(e.id))} onChange={selection.all} />);
  return <Table head={head}>{events.map((e) => (
    <tr key={e.id} className="cursor-pointer hover:bg-raised/50" onClick={() => onOpen(e.id)}>
      {selection && <td onClick={(ev) => ev.stopPropagation()} className="w-8"><input type="checkbox" className="accent-signal" aria-label={`Select ${EVENT_NAMES[e.type]}`} checked={selection.ids.has(e.id)} onChange={() => selection.toggle(e.id)} /></td>}
      <td><button type="button" className="whitespace-nowrap font-medium hover:underline" onClick={(ev) => { ev.stopPropagation(); onOpen(e.id); }}>{EVENT_NAMES[e.type]}</button></td>
      <td><SeverityTag value={e.severity} /></td><td className="whitespace-nowrap text-soft">{dateTime(e.started_at)}</td><td className="whitespace-nowrap text-soft">{eventLength(e)}</td>
      {showSession && <td className="max-w-56 truncate text-soft">{sessionName({ title: e.session_title, subject_label: e.subject_label, device_name: e.device_name })}</td>}
      <td><Review e={e} /></td></tr>))}</Table>;
}
const DETAIL: Record<string, string> = { yaw: "Left/right angle", pitch: "Up/down angle", roll: "Tilt", direction: "Direction", faces: "Faces visible", phone_match: "Phone match", gaze_x: "Horizontal gaze", gaze_y: "Vertical gaze", reason: "Reason", beyond_tracking_range: "Turned beyond trackable range" };
const show = (k: string, v: unknown) => typeof v === "boolean" ? (v ? "Yes" : "No") : ["yaw", "pitch", "roll"].includes(k) ? `${v}°` : k === "phone_match" ? `${v}%` : String(v).replaceAll("_", " ");

export function EventDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const { can } = useAuth(), client = useQueryClient(), toast = useToast();
  const { data: e, error } = useQuery({ queryKey: ["event", id], queryFn: () => api.get<EventDetail>(`/api/events/${id}`) });
  const [note, setNote] = useState("");
  const done = (d: EventDetail) => { client.setQueryData(["event", id], d); client.invalidateQueries({ queryKey: ["events"] }); client.invalidateQueries({ queryKey: ["report"] }); client.invalidateQueries({ queryKey: ["summary"] }); };
  const fail = (x: Error) => toast(x.message, "red");
  const review = useMutation({ mutationFn: (b: { status: string; outcome?: string }) => api.put<EventDetail>(`/api/events/${id}/review`, b), onSuccess: done, onError: fail });
  const add = useMutation({ mutationFn: () => api.post<EventDetail>(`/api/events/${id}/notes`, { body: note }), onSuccess: (d) => { done(d); setNote(""); }, onError: fail });
  const facts: [string, ReactNode][] = e ? [["Severity", <SeverityTag key="s" value={e.severity} />], ["Category", CATEGORY_NAMES[e.category]], ["Started", `${dateTime(e.started_at)} (${time(e.started_at)})`],
    ["Ended", e.ended_at ? time(e.ended_at) : "Ongoing"], ["Observed for", duration(e.duration_s)], ...(e.occurrences > 1 ? [["Episodes merged", e.occurrences] as [string, ReactNode]] : []),
    ...(e.confidence != null ? [["Signal strength", `${Math.round(e.confidence * 100)}%`] as [string, ReactNode]] : []), ...Object.entries(e.details).map(([k, v]) => [DETAIL[k] ?? k, show(k, v)] as [string, ReactNode]),
    ["Session", <Link key="l" className="text-signal hover:underline" to={`/sessions/${e.session_id}`}>{sessionName({ title: e.session_title, subject_label: e.subject_label, device_name: e.device_name })}</Link>], ["Device", e.device_name]] : [];
  return <Dialog side title={e ? EVENT_NAMES[e.type] : "Event"} onClose={onClose}>
    {error ? <Problem error={error} /> : !e ? <Loading /> : <div className="grid gap-6">
      <section><h3 className="mb-2 text-sm text-mute">Machine observation</h3>
        <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2">{facts.map(([k, v]) => <div key={k} className="contents"><dt className="text-mute">{k}</dt><dd className="wrap-anywhere first-letter:uppercase">{v}</dd></div>)}</dl>
        <p className="mt-3 text-[13px] text-mute">Signal strength is the share of frames that support the observation, scaled by image quality. It is not the chance that the observation is correct.</p></section>
      <section className="border-t border-line pt-5"><h3 className="mb-3 text-sm text-mute">Human review</h3>
        {e.review_status === "reviewed" && <p className="mb-3">{e.review_outcome ? OUTCOME_NAMES[e.review_outcome] : "Reviewed"} by {e.reviewer_name ?? "a former member"}, {dateTime(e.reviewed_at)}</p>}
        {can("events.review") && <div className="flex flex-wrap gap-2">{Object.entries(OUTCOME_NAMES).map(([k, v]) => <Button key={k} kind={e.review_outcome === k ? "primary" : "plain"} disabled={review.isPending} onClick={() => review.mutate({ status: "reviewed", outcome: k })}>{v}</Button>)}
          {e.review_status === "reviewed" && <Button kind="quiet" onClick={() => review.mutate({ status: "unreviewed" })}>Undo review</Button>}</div>}
        {e.notes.length > 0 && <ul className="mt-5 grid gap-3">{e.notes.map((n) => <li key={n.id} className="rounded-md bg-raised px-3.5 py-3"><p className="whitespace-pre-wrap wrap-anywhere">{n.body}</p><p className="mt-1 text-[13px] text-mute">{n.author_name}, {dateTime(n.created_at)}</p></li>)}</ul>}
        {can("events.review") ? <form className="mt-5 grid gap-2" onSubmit={(ev) => { ev.preventDefault(); add.mutate(); }}><Field label="Add a note"><textarea className="control min-h-20" maxLength={4000} value={note} onChange={(ev) => setNote(ev.target.value)} /></Field>
          <Button type="submit" className="justify-self-start" disabled={!note.trim()} busy={add.isPending}>Save note</Button></form> : e.notes.length === 0 && e.review_status !== "reviewed" && <p className="text-mute">Nobody has reviewed this event yet.</p>}
      </section></div>}
  </Dialog>;
}
