import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { refresh, setSignedOutHandler, signOut } from "./api";
import type { Me } from "./types";

interface Auth { me: Me | null | undefined; offline: boolean; setMe: (m: Me | null) => void; can: (p: string) => boolean; leave: () => Promise<void> }
const Ctx = createContext<Auth>(null!);
export const useAuth = () => useContext(Ctx);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>();
  const [offline, setOffline] = useState(false);
  const client = useQueryClient();
  useEffect(() => {
    setSignedOutHandler(() => { setMe(null); client.clear(); });
    let timer = 0;
    const start = () => refresh().then((m) => { setOffline(false); setMe(m); }, () => { setOffline(true); timer = window.setTimeout(start, 3000); });
    start();
    return () => clearTimeout(timer);
  }, [client]);
  const leave = useCallback(async () => { await signOut(); client.clear(); setMe(null); }, [client]);
  return <Ctx.Provider value={{ me, offline, setMe, can: (p) => !!me?.permissions.includes(p), leave }}>{children}</Ctx.Provider>;
}
