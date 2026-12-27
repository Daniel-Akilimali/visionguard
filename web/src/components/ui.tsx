import { AlertTriangle, CheckCircle2, ChevronLeft, ChevronRight, Loader2, OctagonAlert, X } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import { SEVERITY_NAMES, STATE_NAMES } from "../lib/format";
import type { SessionState, Severity } from "../lib/types";

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");

const KINDS = {
  primary: "bg-signal text-abyss font-semibold hover:bg-[#6ad6e4]",
  plain: "border border-line bg-raised hover:border-signal",
  danger: "border border-high/60 text-high hover:bg-high/10",
  quiet: "text-soft hover:bg-raised hover:text-ink",
};
export function Button({ kind = "plain", busy, className, children, ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { kind?: keyof typeof KINDS; busy?: boolean }) {
  return (
    <button type="button" {...p} disabled={p.disabled || busy} className={cx("inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-md px-3.5 py-2 text-sm transition-colors disabled:opacity-50", KINDS[kind], className)}>
      {busy && <Loader2 size={16} className="animate-spin" />}{children}
    </button>
  );
}
export const Panel = ({ title, action, children, className, flush }: { title?: ReactNode; action?: ReactNode; children: ReactNode; className?: string; flush?: boolean }) => (
  <section className={cx("min-w-0 rounded-lg border border-line bg-panel", className)}>
    {title && <header className="flex min-h-13 flex-wrap items-center justify-between gap-x-3 px-5 pt-3"><h2 className="font-semibold">{title}</h2>{action}</header>}
    <div className={flush ? "" : "p-5"}>{children}</div>
  </section>
);
export const PageHead = ({ title, children, sub }: { title: string; sub?: ReactNode; children?: ReactNode }) => (
  <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
    <div><h1 className="text-2xl font-semibold tracking-tight">{title}</h1>{sub && <p className="mt-1 max-w-[70ch] text-mute">{sub}</p>}</div>
    {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
  </div>
);
export const Field = ({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) => (
  <label className="block"><span className="mb-1.5 block text-sm text-soft">{label}</span>{children}{hint && <span className="mt-1 block text-[13px] text-mute">{hint}</span>}</label>
);
const SEV = { green: [CheckCircle2, "text-ok"], yellow: [AlertTriangle, "text-warn"], red: [OctagonAlert, "text-high"] } as const;
export function SeverityTag({ value, iconOnly }: { value: Severity; iconOnly?: boolean }) {
  const [Icon, color] = SEV[value];
  return <span className={cx("inline-flex items-center gap-1.5 whitespace-nowrap", color)}><Icon size={16} aria-label={iconOnly ? SEVERITY_NAMES[value] : undefined} />{!iconOnly && SEVERITY_NAMES[value]}</span>;
}
export function StateTag({ value }: { value: SessionState }) {
  const live = value === "active", color = live ? "text-ok" : value === "awaiting_consent" ? "text-signal" : value === "interrupted" ? "text-warn" : "text-mute";
  return <span className={cx("inline-flex items-center gap-2 whitespace-nowrap", color)}><i className={cx("size-2 rounded-full bg-current", live && "live-dot")} />{STATE_NAMES[value]}</span>;
}
export const Empty = ({ title, children }: { title: string; children?: ReactNode }) => (
  <div className="px-6 py-12 text-center"><p className="font-medium">{title}</p>{children && <div className="mx-auto mt-1 max-w-[52ch] text-mute">{children}</div>}</div>
);
export function Problem({ error, retry }: { error: Error; retry?: () => void }) {
  return <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-high/50 bg-high/10 px-4 py-3">{error.message}{retry && <Button onClick={retry}>Try again</Button>}</div>;
}
export const Loading = () => <div className="grid place-items-center py-16 text-mute" role="status"><Loader2 className="animate-spin" /><span className="sr-only">Loading</span></div>;

export function Dialog({ title, onClose, children, side }: { title: string; onClose: () => void; children: ReactNode; side?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  return (
    <dialog ref={ref} onClose={onClose} onMouseDown={(e) => { if (e.target === ref.current) ref.current.close(); }}
      className={cx("border border-line bg-panel p-0 text-ink backdrop:bg-abyss/75", side ? "arrive m-0 ml-auto h-dvh max-h-none w-[min(460px,100vw)] max-w-none border-y-0 border-r-0" : "m-auto w-[min(480px,calc(100vw-32px))] rounded-xl")}>
      <div className="flex items-start justify-between gap-4 px-6 pt-5"><h2 className="text-lg font-semibold">{title}</h2>
        <button type="button" aria-label="Close" onClick={() => ref.current?.close()} className="-mr-2 rounded-md p-1.5 text-mute hover:bg-raised hover:text-ink"><X size={18} /></button></div>
      <div className="px-6 pb-6 pt-4">{children}</div>
    </dialog>
  );
}
export function Pager({ page, size, total, onPage }: { page: number; size: number; total: number; onPage: (p: number) => void }) {
  if (total <= size) return null;
  const last = Math.ceil(total / size);
  return (
    <div className="flex items-center justify-between border-t border-line px-5 py-3 text-sm text-mute"><span>{(page - 1) * size + 1} to {Math.min(page * size, total)} of {total.toLocaleString()}</span>
      <div className="flex gap-2"><Button aria-label="Previous page" disabled={page <= 1} onClick={() => onPage(page - 1)}><ChevronLeft size={16} /></Button><Button aria-label="Next page" disabled={page >= last} onClick={() => onPage(page + 1)}><ChevronRight size={16} /></Button></div></div>
  );
}
export const Table = ({ head, children }: { head: ReactNode[]; children: ReactNode }) => (
  <div className="overflow-x-auto"><table className="w-full text-left text-sm">
    <thead><tr className="border-b border-line text-mute">{head.map((h, i) => <th key={i} className="whitespace-nowrap px-4 py-2.5 font-medium first:pl-5 last:pr-5">{h}</th>)}</tr></thead>
    <tbody className="[&_td]:px-4 [&_td]:py-3 [&_td:first-child]:pl-5 [&_td:last-child]:pr-5 [&>tr+tr]:border-t [&>tr]:border-line/70">{children}</tbody></table></div>
);

interface Toast { id: number; text: string; severity: Severity }
const ToastCtx = createContext<(text: string, severity?: Severity) => void>(() => {});
export const useToast = () => useContext(ToastCtx);
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const next = useRef(0);
  const push = useCallback((text: string, severity: Severity = "green") => {
    const id = ++next.current;
    setItems((x) => [...x.slice(-3), { id, text, severity }]);
    setTimeout(() => setItems((x) => x.filter((t) => t.id !== id)), severity === "red" ? 8000 : 5000);
  }, []);
  return <ToastCtx.Provider value={push}>{children}
    <div aria-live="polite" className="pointer-events-none fixed bottom-5 right-5 z-50 grid w-80 max-w-[calc(100vw-40px)] gap-2">
      {items.map((t) => <div key={t.id} className={cx("arrive pointer-events-auto flex gap-3 rounded-lg border bg-raised px-4 py-3 shadow-xl shadow-abyss/60", t.severity === "red" ? "border-high" : t.severity === "yellow" ? "border-warn/70" : "border-line")}>
        <span className="mt-0.5"><SeverityTag value={t.severity} iconOnly /></span><span className="min-w-0 flex-1 wrap-anywhere">{t.text}</span>
        <button type="button" aria-label="Dismiss" className="self-start text-mute hover:text-ink" onClick={() => setItems((x) => x.filter((i) => i.id !== t.id))}><X size={16} /></button></div>)}
    </div></ToastCtx.Provider>;
}
