import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { EventDrawer, EventTable } from "../components/events";
import { Button, Empty, Loading, PageHead, Pager, Panel, Problem, useToast } from "../components/ui";
import { api, query } from "../lib/api";
import { useAuth } from "../lib/auth";
import { CATEGORY_NAMES, EVENT_NAMES } from "../lib/format";
import type { MonitorEvent, Page } from "../lib/types";

const SIZE = 50;
const day = (d: string | null, plus = 0) => { if (!d) return undefined; const x = new Date(`${d}T00:00`); x.setDate(x.getDate() + plus); return x.toISOString(); };
export default function Events() {
  const [p, setP] = useSearchParams(), { can } = useAuth(), toast = useToast(), client = useQueryClient();
  const [open, setOpen] = useState<string>(), [ids, setIds] = useState(new Set<string>()), [text, setText] = useState(p.get("q") ?? ""), [exporting, setExporting] = useState(false);
  const page = Number(p.get("page") ?? 1);
  const set = (k: string, v: string) => setP((old) => { const n = new URLSearchParams(old); if (v) n.set(k, v); else n.delete(k); if (k !== "page") n.delete("page"); return n; }, { replace: true });
  useEffect(() => { if (text === (p.get("q") ?? "")) return; const t = setTimeout(() => set("q", text), 300); return () => clearTimeout(t); });
  const filters = { q: p.get("q"), category: p.get("category"), type: p.get("type"), severity: p.get("severity"), review_status: p.get("review_status"), date_from: day(p.get("from")), date_to: day(p.get("to"), 1) };
  const { data, error, refetch } = useQuery({ queryKey: ["events", "list", filters, page], queryFn: () => api.get<Page<MonitorEvent>>(`/api/events${query({ ...filters, page, size: SIZE })}`), placeholderData: keepPreviousData });
  useEffect(() => setIds(new Set()), [p]);
  const bulk = useMutation({ mutationFn: () => api.post<{ updated: number }>("/api/events/review", { ids: [...ids] }), onSuccess: (r) => { toast(`${r.updated} marked as reviewed`); setIds(new Set()); client.invalidateQueries({ queryKey: ["events"] }); }, onError: (e) => toast(e.message, "red") });
  const pick = (k: string, label: string, options: Record<string, string>) => <select aria-label={label} className="control w-auto" value={p.get(k) ?? ""} onChange={(e) => set(k, e.target.value)}><option value="">{label}</option>{Object.entries(options).map(([v, n]) => <option key={v} value={v}>{n}</option>)}</select>;
  const filtered = [...p.keys()].some((k) => k !== "page");
  return <>
    <PageHead title="Events" sub="Every observation recorded by the monitoring agents.">
      {can("reports.export") && <Button busy={exporting} onClick={async () => { setExporting(true); try { await api.download(`/api/events.csv${query(filters)}`); } catch (e) { toast((e as Error).message, "red"); } setExporting(false); }}><Download size={16} />Export CSV</Button>}</PageHead>
    <div className="mb-4 flex flex-wrap items-center gap-2">
      <div className="relative min-w-56 flex-1"><Search size={16} className="absolute left-3 top-3 text-mute" /><input type="search" aria-label="Search events" placeholder="Search session, person, device or note" className="control pl-9" value={text} onChange={(e) => setText(e.target.value)} /></div>
      {pick("category", "All categories", CATEGORY_NAMES)}{pick("type", "All types", EVENT_NAMES)}{pick("severity", "All severities", { observed: "Notice or high", yellow: "Notice", red: "High priority", green: "Normal" })}{pick("review_status", "Any review status", { unreviewed: "Unreviewed", reviewed: "Reviewed" })}
      <input type="date" aria-label="From date" className="control w-auto" value={p.get("from") ?? ""} max={p.get("to") ?? undefined} onChange={(e) => set("from", e.target.value)} /><span className="text-mute">to</span><input type="date" aria-label="To date" className="control w-auto" value={p.get("to") ?? ""} min={p.get("from") ?? undefined} onChange={(e) => set("to", e.target.value)} />
      {filtered && <Button kind="quiet" onClick={() => { setText(""); setP({}, { replace: true }); }}>Clear</Button>}
    </div>
    {ids.size > 0 && <div className="mb-4 flex items-center gap-3 rounded-lg border border-signal/50 bg-raised px-4 py-2.5"><span>{ids.size} selected</span><Button kind="primary" busy={bulk.isPending} onClick={() => bulk.mutate()}>Mark as reviewed</Button></div>}
    {error ? <Problem error={error} retry={refetch} /> : !data ? <Loading /> : <Panel flush>
      {data.items.length ? <EventTable events={data.items} onOpen={setOpen} showSession selection={can("events.review") ? { ids, toggle: (id) => setIds((s) => { const n = new Set(s); if (!n.delete(id)) n.add(id); return n; }), all: () => setIds((s) => new Set(data.items.every((e) => s.has(e.id)) ? [] : data.items.map((e) => e.id))) } : undefined} />
        : <Empty title={filtered ? "No events match these filters" : "No events yet"}>{filtered ? "Remove a filter or widen the dates." : "Events appear as soon as a session records something."}</Empty>}
      <Pager page={page} size={SIZE} total={data.total} onPage={(n) => set("page", String(n))} /></Panel>}
    {open && <EventDrawer id={open} onClose={() => setOpen(undefined)} />}
  </>;
}
