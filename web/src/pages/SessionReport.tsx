import { useQuery } from "@tanstack/react-query";
import { FileDown } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ComparisonChart, TimelineChart } from "../components/charts";
import { EventDrawer, EventTable } from "../components/events";
import { Button, Empty, Loading, PageHead, Panel, Problem, StateTag, Table, useToast } from "../components/ui";
import { api, query } from "../lib/api";
import { useAuth } from "../lib/auth";
import { dateTime, duration, EVENT_NAMES, OUTCOME_NAMES, sessionName, timezone } from "../lib/format";
import type { Report } from "../lib/types";

export default function SessionReport() {
  const { id } = useParams(), { can } = useAuth(), toast = useToast();
  const [open, setOpen] = useState<string>(), [busy, setBusy] = useState("");
  const { data: r, error, refetch } = useQuery({ queryKey: ["report", id], queryFn: () => api.get<Report>(`/api/sessions/${id}/report`) });
  if (error) return <Problem error={error} retry={refetch} />;
  if (!r) return <Loading />;
  const s = r.session, observed = r.events.filter((e) => e.severity !== "green");
  const get = async (kind: "pdf" | "csv") => { setBusy(kind); try { await api.download(`/api/sessions/${id}/report.${kind}${kind === "pdf" ? query({ tz: timezone }) : ""}`); } catch (e) { toast((e as Error).message, "red"); } setBusy(""); };
  const outcomes = Object.entries(OUTCOME_NAMES).map(([k, v]) => [v, r.events.filter((e) => e.review_outcome === k).length] as const).filter(([, n]) => n);
  return <>
    <PageHead title={sessionName(s)} sub={<span className="flex flex-wrap items-center gap-x-4"><StateTag value={s.state} />{s.started_at ? dateTime(s.started_at) : `Requested ${dateTime(s.created_at)}`}</span>}>
      {s.state === "active" && <Link to={`/live?session=${s.id}`} className="px-3 text-signal hover:underline">Watch live</Link>}
      {can("reports.export") && <><Button busy={busy === "csv"} onClick={() => get("csv")}><FileDown size={16} />CSV</Button><Button kind="primary" busy={busy === "pdf"} onClick={() => get("pdf")}><FileDown size={16} />PDF report</Button></>}</PageHead>
    <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_360px]">
      <div className="grid min-w-0 content-start gap-5">
        <Panel title="Machine observations">
          <p className="text-lg">{r.observed} in {duration(r.seconds)}: <span className="text-warn">{r.warning} notices</span> and <span className="text-high">{r.high} high priority</span>{r.per_hour !== null && `, ${r.per_hour} per hour`}.</p>
          {observed.length > 0 && r.timeline.length > 0 && <div className="mt-5"><TimelineChart data={r.timeline} /></div>}
          {r.breakdown.length > 0 && <div className="-mx-5 mt-4 border-t border-line"><Table head={["Observation", "Events", "Episodes", "Total time", "Longest", "High priority"]}>{r.breakdown.map((b) => <tr key={b.type}><td className="font-medium">{EVENT_NAMES[b.type]}</td><td>{b.count}</td><td>{b.occurrences}</td><td>{duration(b.total_s)}</td><td>{duration(b.longest_s)}</td><td>{b.high}</td></tr>)}</Table></div>}
        </Panel>
        <Panel title="Event log" flush>{r.events.length ? <div className="pt-2"><EventTable events={r.events} onOpen={setOpen} /></div> : <Empty title="No events were recorded" />}</Panel>
      </div>
      <div className="grid content-start gap-5">
        <Panel title="Human review"><p>{r.reviewed} of {r.observed} observations reviewed.</p>{outcomes.length > 0 && <ul className="mt-2 text-soft">{outcomes.map(([v, n]) => <li key={v}>{v}: {n}</li>)}</ul>}<p className="mt-3 text-[13px] text-mute">Observations describe what was visible, not why. Conclusions belong to the reviewer.</p></Panel>
        <Panel title="Session details"><dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">{([["Person", s.subject_label || "Not given"], ["Device", s.device_name], ["Camera", [s.camera_name, s.camera_resolution].filter(Boolean).join(", ") || "–"], ["Profile", s.profile_name], ["Consent", dateTime(s.consent_at)], ["Started", dateTime(s.started_at)], ["Ended", dateTime(s.ended_at)], ["End reason", s.end_reason?.replaceAll("_", " ") ?? "–"]] as const).map(([k, v]) => <div key={k} className="contents"><dt className="text-mute">{k}</dt><dd className="wrap-anywhere first-letter:uppercase">{v}</dd></div>)}</dl></Panel>
        <Panel title="Earlier sessions">{r.comparison.sessions.length > 1 ? <><p className="mb-3 text-sm text-mute">Observations per hour, same {r.comparison.basis === "subject" ? "person" : "device"}. Sessions under 3 minutes have no rate.</p>{r.comparison.sessions.some((x) => x.per_hour !== null) && <ComparisonChart data={r.comparison} />}
          <ul className="mt-3 grid gap-1.5 text-sm">{r.comparison.sessions.map((x) => <li key={x.id} className="flex justify-between gap-3">{x.current ? <span className="text-signal">This session</span> : <Link className="truncate hover:underline" to={`/sessions/${x.id}`}>{dateTime(x.started_at)}</Link>}<span className="whitespace-nowrap text-soft">{x.observed} in {duration(x.seconds)}</span></li>)}</ul></> : <p className="text-mute">Nothing earlier to compare with yet.</p>}</Panel>
      </div>
    </div>
    {open && <EventDrawer id={open} onClose={() => setOpen(undefined)} />}
  </>;
}
