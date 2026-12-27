import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { DailyChart, TypeChart } from "../components/charts";
import { EventDrawer, EventTable } from "../components/events";
import { Button, cx, Empty, Loading, PageHead, Panel, Problem, StateTag } from "../components/ui";
import { api, query } from "../lib/api";
import { duration, sessionName, seconds, timezone } from "../lib/format";
import { useLive } from "../lib/live";
import type { MonitorEvent, Page, Session, Summary, Trends } from "../lib/types";

const Figure = ({ label, value, tone, to }: { label: string; value: number; tone?: string; to: string }) => (
  <Link to={to} className="group block rounded-md px-3 py-2 -mx-3 hover:bg-raised"><span className={cx("block text-3xl font-semibold leading-tight", tone)}>{value.toLocaleString()}</span><span className="text-sm text-mute group-hover:text-soft">{label}</span></Link>
);
function change(now: number | null, before: number | null) {
  if (now === null || before === null || before === 0) return "No earlier period to compare";
  const p = Math.round(((now - before) / before) * 100);
  return p === 0 ? "Same as the period before" : `${Math.abs(p)}% ${p > 0 ? "more" : "less"} than the period before`;
}
export default function Overview() {
  const [days, setDays] = useState(14), [open, setOpen] = useState<string>();
  const { connected } = useLive(), navigate = useNavigate();
  const summary = useQuery({ queryKey: ["summary"], queryFn: () => api.get<Summary>("/api/analytics/summary"), refetchInterval: 60_000 });
  const trends = useQuery({ queryKey: ["trends", days], queryFn: () => api.get<Trends>(`/api/analytics/trends${query({ days, tz: timezone })}`) });
  const live = useQuery({ queryKey: ["sessions", "open"], queryFn: () => api.get<Page<Session>>("/api/sessions?state=open&size=10") });
  const recent = useQuery({ queryKey: ["events", "recent"], queryFn: () => api.get<Page<MonitorEvent>>("/api/events?size=8") });
  if (summary.error) return <Problem error={summary.error} retry={summary.refetch} />;
  const s = summary.data, t = trends.data;
  if (!s) return <Loading />;
  return <>
    <PageHead title="Overview"><Button kind="primary" onClick={() => navigate("/live")}>Open live monitoring</Button></PageHead>
    <div className="grid gap-5">
      <section className="grid gap-x-10 gap-y-6 rounded-lg border border-line bg-panel p-6 md:grid-cols-[2fr_2fr_4fr]">
        {([["Sessions", "grid-cols-2", <><Figure key="a" label="Live now" value={s.sessions_active} tone={s.sessions_active ? "text-ok" : ""} to="/live" /><Figure key="b" label="Total" value={s.sessions_total} to="/sessions" /></>],
          ["Devices", "grid-cols-2", <><Figure key="a" label="Online" value={s.devices_online} to="/devices" /><Figure key="b" label="Registered" value={s.devices_total} to="/devices" /></>],
          ["Events", "grid-cols-2 sm:grid-cols-4", <><Figure key="a" label="High priority" value={s.events_high} tone={s.events_high ? "text-high" : ""} to="/events?severity=red" /><Figure key="b" label="Notices" value={s.events_warning} tone={s.events_warning ? "text-warn" : ""} to="/events?severity=yellow" /><Figure key="c" label="Not reviewed" value={s.events_unreviewed} to="/events?severity=observed&review_status=unreviewed" /><Figure key="d" label="Total" value={s.events_total} to="/events" /></>],
        ] as const).map(([title, cols, body]) => <div key={title} className="md:not-first:border-l md:not-first:border-line md:not-first:pl-8"><h2 className="mb-2 font-medium text-soft">{title}</h2><div className={cx("grid gap-x-8", cols)}>{body}</div></div>)}
      </section>
      <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_380px]">
        <Panel title="Observations per day" action={<div className="flex" role="group" aria-label="Period">{[7, 14, 30, 90].map((d) => <Button key={d} kind="quiet" aria-pressed={d === days} className={cx("px-2.5 py-1", d === days && "bg-raised text-ink")} onClick={() => setDays(d)}>{d} days</Button>)}</div>}>
          {trends.error ? <Problem error={trends.error} /> : !t ? <Loading /> : <>
            {t.current.observations ? <DailyChart data={t.daily} /> : <Empty title="No observations in this period">They appear here as sessions run.</Empty>}
            <dl className="mt-4 grid gap-4 border-t border-line pt-4 sm:grid-cols-3">
              <div><dt className="text-sm text-mute">Monitored time</dt><dd className="font-semibold">{duration(t.current.hours * 3600)}</dd><dd className="text-[13px] text-mute">{change(t.current.hours, t.previous.hours)}</dd></div>
              <div><dt className="text-sm text-mute">Observations</dt><dd className="font-semibold">{t.current.observations}</dd><dd className="text-[13px] text-mute">{change(t.current.observations, t.previous.observations)}</dd></div>
              <div><dt className="text-sm text-mute">Observations per hour</dt><dd className="font-semibold">{t.current.per_hour ?? "–"}</dd><dd className="text-[13px] text-mute">{change(t.current.per_hour, t.previous.per_hour)}</dd></div>
            </dl></>}
        </Panel>
        <div className="grid content-start gap-5">
          <Panel title="Connection"><ul className="grid gap-2">
            <li className="flex justify-between"><span className="text-soft">Live updates</span><span className={connected ? "text-ok" : "text-warn"}>{connected ? "Connected" : "Reconnecting"}</span></li>
            <li className="flex justify-between"><span className="text-soft">Devices online</span><span>{s.devices_online} of {s.devices_total}</span></li></ul></Panel>
          <Panel title="Open sessions">{live.data?.items.length ? <ul className="grid gap-3">{live.data.items.map((x) => <li key={x.id}><Link to={`/live?session=${x.id}`} className="flex items-center justify-between gap-3 hover:underline"><span className="min-w-0"><span className="block truncate">{sessionName(x)}</span><span className="text-[13px] text-mute">{x.device_name}{x.started_at && `, ${duration(seconds(x))}`}</span></span><StateTag value={x.state} /></Link></li>)}</ul> : <p className="text-mute">Nobody is being monitored right now.</p>}</Panel>
          <Panel title="By type">{t?.types.length ? <TypeChart data={t.types} /> : <p className="text-mute">Nothing in this period.</p>}</Panel>
        </div>
      </div>
      <Panel title="Recent activity" action={<Link className="text-sm text-signal hover:underline" to="/events">All events</Link>} flush>
        {recent.data?.items.length ? <div className="pt-2"><EventTable events={recent.data.items} onOpen={setOpen} showSession /></div> : <Empty title="No activity yet">Pair a computer under <Link className="text-signal hover:underline" to="/devices">Devices</Link>, then start a session.</Empty>}
      </Panel>
    </div>
    {open && <EventDrawer id={open} onClose={() => setOpen(undefined)} />}
  </>;
}
