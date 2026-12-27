import { Bar, BarChart, CartesianGrid, LabelList, Legend, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis, Cell } from "recharts";
import { duration, EVENT_NAMES } from "../lib/format";
import type { Report, Trends } from "../lib/types";

const INK = "#b4c3d6", GRID = "#1f334e", SURFACE = "#0e1b2e";
const axis = { stroke: GRID, tick: { fill: INK, fontSize: 12 }, tickLine: false } as const;
const tip = { contentStyle: { background: "#15263d", border: `1px solid ${GRID}`, borderRadius: 8, color: "#e6edf6" }, itemStyle: { color: "#e6edf6" }, cursor: { fill: "#15263d", opacity: 0.6 } } as const;
const legend = (v: string) => <span style={{ color: INK, fontSize: 13 }}>{v}</span>;

// Colours are fixed per severity; a 2px surface stroke separates stacked segments.
const severityBars = [
  <Bar key="y" dataKey="yellow" name="Notice" stackId="s" fill="#bd8600" stroke={SURFACE} strokeWidth={2} maxBarSize={28} isAnimationActive={false} />,
  <Bar key="r" dataKey="red" name="High priority" stackId="s" fill="#f0506e" stroke={SURFACE} strokeWidth={2} radius={[4, 4, 0, 0]} maxBarSize={28} isAnimationActive={false} />,
];
export function DailyChart({ data }: { data: Trends["daily"] }) {
  const day = (d: string) => new Date(`${d}T12:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });
  return <ResponsiveContainer width="100%" height={260}><BarChart data={data} margin={{ left: -18, right: 4, top: 8 }}>
    <CartesianGrid vertical={false} stroke={GRID} /><XAxis dataKey="date" tickFormatter={day} minTickGap={24} {...axis} /><YAxis allowDecimals={false} {...axis} axisLine={false} />
    <Tooltip {...tip} labelFormatter={(d) => day(String(d))} /><Legend formatter={legend} iconType="square" iconSize={10} />{severityBars}</BarChart></ResponsiveContainer>;
}
export function TimelineChart({ data }: { data: Report["timeline"] }) {
  return <ResponsiveContainer width="100%" height={220}><BarChart data={data} margin={{ left: -18, right: 4, top: 8 }}>
    <CartesianGrid vertical={false} stroke={GRID} /><XAxis dataKey="offset_s" tickFormatter={(s) => duration(Number(s))} minTickGap={36} {...axis} /><YAxis allowDecimals={false} {...axis} axisLine={false} />
    <Tooltip {...tip} labelFormatter={(s) => `From ${duration(Number(s))}`} /><Legend formatter={legend} iconType="square" iconSize={10} />{severityBars}</BarChart></ResponsiveContainer>;
}
export function TypeChart({ data }: { data: { type: string; count: number }[] }) {
  return <ResponsiveContainer width="100%" height={Math.max(120, data.length * 38 + 10)}><BarChart data={data.map((d) => ({ ...d, name: EVENT_NAMES[d.type] }))} layout="vertical" margin={{ left: 0, right: 36 }}>
    <XAxis type="number" hide allowDecimals={false} /><YAxis type="category" dataKey="name" width={150} {...axis} axisLine={false} tick={{ fill: INK, fontSize: 13 }} /><Tooltip {...tip} />
    <Bar dataKey="count" name="Events" fill="#1f9bb0" radius={[0, 4, 4, 0]} maxBarSize={18} isAnimationActive={false}><LabelList dataKey="count" position="right" fill={INK} fontSize={13} /></Bar></BarChart></ResponsiveContainer>;
}
export function ComparisonChart({ data }: { data: Report["comparison"] }) {
  const rows = data.sessions.map((s) => ({ ...s, label: new Date(s.started_at).toLocaleDateString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) }));
  return <ResponsiveContainer width="100%" height={220}><BarChart data={rows} margin={{ left: -18, right: 4, top: 8 }}>
    <CartesianGrid vertical={false} stroke={GRID} /><XAxis dataKey="label" minTickGap={12} {...axis} /><YAxis {...axis} axisLine={false} /><Tooltip {...tip} />
    {data.median_per_hour != null && <ReferenceLine y={data.median_per_hour} stroke={INK} strokeDasharray="4 4" label={{ value: `Earlier median ${data.median_per_hour}`, fill: INK, fontSize: 12, position: "insideTopLeft" }} />}
    <Bar dataKey="per_hour" name="Observations per hour" radius={[4, 4, 0, 0]} maxBarSize={36} isAnimationActive={false}>{rows.map((r) => <Cell key={r.id} fill={r.current ? "#3ec4d6" : "#3b5876"} />)}</Bar></BarChart></ResponsiveContainer>;
}
