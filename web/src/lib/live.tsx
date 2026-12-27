import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { freshToken } from "./api";
import type { LiveMessage } from "./types";

type Listener = (m: LiveMessage) => void;
interface Live { connected: boolean; subscribe: (fn: Listener) => () => void; watch: (sessionId: string | null) => void }
const Ctx = createContext<Live>(null!);
export const useLive = () => useContext(Ctx);

/** Calls `fn` for every live message, always with the latest closure. */
export function useLiveMessages(fn: Listener) {
  const { subscribe } = useLive();
  const ref = useRef(fn);
  useEffect(() => { ref.current = fn; });
  useEffect(() => subscribe((m) => ref.current(m)), [subscribe]);
}

export function LiveProvider({ children }: { children: ReactNode }) {
  const client = useQueryClient();
  const listeners = useRef(new Set<Listener>());
  const socket = useRef<WebSocket | null>(null);
  const watching = useRef<string | null>(null);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    let stopped = false, delay = 1000, retry = 0, timers: number[] = [], stale = 0;
    // Bursts of events cause one refetch, not one per event.
    const invalidate = (...keys: string[]) => {
      keys.forEach((k) => dirty.add(k));
      stale ||= window.setTimeout(() => { stale = 0; dirty.forEach((k) => client.invalidateQueries({ queryKey: [k] })); dirty.clear(); }, 400);
    };
    const dirty = new Set<string>();
    async function open() {
      const token = await freshToken().catch(() => null);
      if (stopped) return;
      if (!token) { retry = window.setTimeout(open, delay); return; }
      const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/dashboard`);
      socket.current = ws;
      const say = (m: object) => { if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(m)); };
      ws.onopen = () => {
        say({ type: "auth", access_token: token });
        timers = [window.setInterval(() => say({ type: "ping" }), 20_000),
          window.setInterval(async () => { const t = await freshToken().catch(() => null); if (t) say({ type: "auth", access_token: t }); }, 240_000)];
      };
      ws.onmessage = (e) => {
        const m = JSON.parse(e.data) as LiveMessage;
        if (m.type === "ready") {
          delay = 1000; setConnected(true); say({ type: "watch", session_id: watching.current });
          invalidate("sessions", "events", "devices", "summary", "trends", "report", "event");  // whatever was missed while disconnected
        }
        if (m.type === "event") invalidate("events", "summary", "trends", "report", "event", "sessions");
        if (m.type === "session") invalidate("sessions", "summary", "trends", "report");
        if (m.type === "device") invalidate("devices", "summary", "sessions");
        listeners.current.forEach((fn) => fn(m));
      };
      ws.onclose = (e) => {
        timers.forEach(clearInterval);
        if (e.code === 1001 && !stopped) { retry = window.setTimeout(open, 100); return; }  // planned renewal by the host
        setConnected(false);
        if (!stopped) { retry = window.setTimeout(open, delay); delay = Math.min(delay * 2, 15_000); }
      };
    }
    open();
    return () => { stopped = true; clearTimeout(retry); clearTimeout(stale); timers.forEach(clearInterval); socket.current?.close(); };
  }, [client]);

  const subscribe = useCallback((fn: Listener) => { listeners.current.add(fn); return () => { listeners.current.delete(fn); }; }, []);
  const watch = useCallback((id: string | null) => {
    watching.current = id;
    if (socket.current?.readyState === WebSocket.OPEN) socket.current.send(JSON.stringify({ type: "watch", session_id: id }));
  }, []);
  return <Ctx.Provider value={useMemo(() => ({ connected, subscribe, watch }), [connected, subscribe, watch])}>{children}</Ctx.Provider>;
}
