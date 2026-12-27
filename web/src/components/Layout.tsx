import { Activity, Bell, FileText, Gauge, LogOut, Menu, MonitorSmartphone, ScrollText, Settings, SlidersHorizontal, Users, Video } from "lucide-react";
import { useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../lib/auth";
import { EVENT_NAMES, ROLE_NAMES, sessionName } from "../lib/format";
import { useLive, useLiveMessages } from "../lib/live";
import { cx, useToast } from "./ui";

const NAV = [
  { to: "/", label: "Overview", icon: Gauge }, { to: "/live", label: "Live monitoring", icon: Video }, { to: "/events", label: "Events", icon: Bell },
  { to: "/sessions", label: "Sessions and reports", icon: FileText }, { to: "/devices", label: "Devices", icon: MonitorSmartphone },
  { to: "/profiles", label: "Monitoring profiles", icon: SlidersHorizontal }, { to: "/team", label: "Team", icon: Users, need: "org.manage" },
  { to: "/audit", label: "Audit log", icon: ScrollText, need: "audit.read" }, { to: "/settings", label: "Settings", icon: Settings },
];
export const Brand = () => <span className="flex items-center gap-2.5 text-lg font-semibold tracking-tight"><img src="/mark.svg" alt="" className="size-6" />VisionGuard</span>;

export function Layout() {
  const { me, can, leave } = useAuth();
  const { connected } = useLive();
  const [open, setOpen] = useState(false);
  const toast = useToast(), navigate = useNavigate(), { pathname } = useLocation();
  useLiveMessages((m) => {
    if (m.type === "event" && m.notify) toast(`${EVENT_NAMES[m.event.type]}${m.change === "escalated" ? " (continuing)" : ""}: ${sessionName({ title: m.event.session_title, subject_label: m.event.subject_label, device_name: m.event.device_name })}`, m.event.severity);
    if (m.type === "session" && m.session.state === "declined") toast(`Monitoring request declined on ${m.session.device_name}`, "yellow");
  });
  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-[236px_minmax(0,1fr)]">
      <header className="flex items-center justify-between border-b border-line px-4 py-3 lg:hidden"><Brand />
        <button type="button" aria-label="Menu" aria-expanded={open} onClick={() => setOpen(!open)} className="rounded-md p-2 hover:bg-raised"><Menu size={20} /></button></header>
      <aside className={cx("border-line bg-abyss/50 lg:sticky lg:top-0 lg:flex lg:h-dvh lg:flex-col lg:border-r", open ? "block border-b" : "hidden")}>
        <div className="hidden px-5 pb-6 pt-5 lg:block"><Brand /></div>
        <nav aria-label="Main" className="grid gap-0.5 p-3 lg:py-0">
          {NAV.filter((n) => !n.need || can(n.need)).map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} end={to === "/"} onClick={() => setOpen(false)}
              className={({ isActive }) => cx("flex items-center gap-3 rounded-md px-3 py-2 transition-colors", isActive ? "bg-raised font-medium text-ink [&_svg]:text-signal" : "text-soft hover:bg-raised/60 hover:text-ink")}>
              <Icon size={18} />{label}</NavLink>))}
        </nav>
        <div className="mt-auto border-t border-line p-4 text-sm">
          <p role="status" className={cx("mb-3 flex items-center gap-2", connected ? "text-soft" : "text-warn")}><Activity size={16} className={connected ? "text-ok" : ""} />{connected ? "Live updates on" : "Reconnecting"}</p>
          <div className="flex items-center justify-between gap-2"><div className="min-w-0"><p className="truncate font-medium">{me?.name}</p><p className="truncate text-mute">{ROLE_NAMES[me?.role ?? ""]}, {me?.organisation.name}</p></div>
            <button type="button" aria-label="Sign out" title="Sign out" onClick={() => { leave(); navigate("/"); }} className="rounded-md p-2 text-mute hover:bg-raised hover:text-ink"><LogOut size={17} /></button></div>
        </div>
      </aside>
      <main key={pathname.split("/")[1]} className="mx-auto w-full max-w-[1480px] min-w-0 p-4 sm:p-6 lg:p-8"><Outlet /></main>
    </div>
  );
}
