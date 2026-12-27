import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Loading, PageHead, Pager, Panel, Problem, Table } from "../components/ui";
import { api, query } from "../lib/api";
import { dateTime } from "../lib/format";
import type { Page } from "../lib/types";

interface Entry { id: number; at: string; actor: string; action: string; target: string; ip: string | null; detail: Record<string, unknown> }
export default function Audit() {
  const [page, setPage] = useState(1);
  const { data, error, refetch } = useQuery({ queryKey: ["audit", page], queryFn: () => api.get<Page<Entry>>(`/api/organisation/audit${query({ page, size: 50 })}`), placeholderData: keepPreviousData });
  return <><PageHead title="Audit log" sub="Who did what in this organisation." />{error ? <Problem error={error} retry={refetch} /> : !data ? <Loading /> : <Panel flush><Table head={["When", "Who", "Action", "Target", "Details", "Address"]}>{data.items.map((a) => <tr key={a.id}><td className="whitespace-nowrap text-soft">{dateTime(a.at)}</td><td className="max-w-52 truncate">{a.actor}</td><td className="whitespace-nowrap">{a.action.replace(/[._]/g, " ").replace(/^./, (c) => c.toUpperCase())}</td><td className="max-w-52 truncate text-soft">{a.target}</td><td className="text-soft">{Object.entries(a.detail).filter(([, v]) => v !== null).map(([k, v]) => `${k.replaceAll("_", " ")}: ${v}`).join(", ")}</td><td className="text-mute">{a.ip}</td></tr>)}</Table><Pager page={page} size={50} total={data.total} onPage={setPage} /></Panel>}</>;
}
