import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Empty, Loading, PageHead, Pager, Panel, Problem, StateTag, Table } from "../components/ui";
import { api, query } from "../lib/api";
import { dateTime, duration, seconds, sessionName, STATE_NAMES } from "../lib/format";
import type { Page, Session } from "../lib/types";

export default function Sessions() {
  const [page, setPage] = useState(1), [state, setState] = useState(""), [q, setQ] = useState(""), navigate = useNavigate();
  const { data, error, refetch } = useQuery({ queryKey: ["sessions", "list", page, state, q], queryFn: () => api.get<Page<Session>>(`/api/sessions${query({ page, size: 25, state, q })}`), placeholderData: keepPreviousData });
  return <>
    <PageHead title="Sessions and reports" sub="Open a session for its full report, PDF and CSV." />
    <div className="mb-4 flex flex-wrap gap-2"><input type="search" aria-label="Search sessions" placeholder="Search title or person" className="control max-w-sm" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
      <select aria-label="Status" className="control w-auto" value={state} onChange={(e) => { setState(e.target.value); setPage(1); }}><option value="">Any status</option>{Object.entries(STATE_NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></div>
    {error ? <Problem error={error} retry={refetch} /> : !data ? <Loading /> : <Panel flush>{data.items.length ? <Table head={["Session", "Device", "Status", "Started", "Monitored", "Notices", "High priority"]}>{data.items.map((s) => (
      <tr key={s.id} className="cursor-pointer hover:bg-raised/50" onClick={() => navigate(`/sessions/${s.id}`)}>
        <td className="max-w-72"><Link to={`/sessions/${s.id}`} onClick={(e) => e.stopPropagation()} className="block truncate font-medium hover:underline">{sessionName(s)}</Link>{s.title && s.subject_label && <span className="block truncate text-[13px] text-mute">{s.subject_label}</span>}</td>
        <td className="whitespace-nowrap text-soft">{s.device_name}</td><td><StateTag value={s.state} /></td><td className="whitespace-nowrap text-soft">{dateTime(s.started_at)}</td><td className="whitespace-nowrap text-soft">{s.started_at ? duration(seconds(s)) : "–"}</td><td className={s.counts.yellow ? "text-warn" : "text-mute"}>{s.counts.yellow ?? 0}</td><td className={s.counts.red ? "text-high" : "text-mute"}>{s.counts.red ?? 0}</td></tr>))}</Table>
      : <Empty title={q || state ? "No sessions match" : "No sessions yet"}>{!q && !state && <Link className="text-signal hover:underline" to="/live">Start the first one</Link>}</Empty>}<Pager page={page} size={25} total={data.total} onPage={setPage} /></Panel>}
  </>;
}
