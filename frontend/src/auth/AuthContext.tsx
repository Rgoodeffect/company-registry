import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, authEvents } from "../api/client";
import type { Me } from "../api/types";

interface AuthState {
  user: Me | null;
  ready: boolean;
  can: (...perms: string[]) => boolean;
  canAny: (...perms: string[]) => boolean;
  login: (username: string, password: string) => Promise<Me>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
  setUser: (u: Me | null) => void;
  expired: boolean;
}

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<Me | null>(null);
  const [ready, setReady] = useState(false);
  const [expired, setExpired] = useState(false);

  const refresh = useCallback(async () => {
    try {
      setUser(await api<Me>("/auth/me", { silent401: true }));
    } catch {
      setUser(null);
    } finally {
      setReady(true);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const onExpired = () => {
      setUser(null);
      setExpired(true);
    };
    const onMustChange = () => setUser((u) => (u ? { ...u, must_change_password: true } : u));
    authEvents.addEventListener("expired", onExpired);
    authEvents.addEventListener("must-change", onMustChange);
    return () => {
      authEvents.removeEventListener("expired", onExpired);
      authEvents.removeEventListener("must-change", onMustChange);
    };
  }, [refresh]);

  const value = useMemo<AuthState>(() => {
    const perms = new Set(user?.permissions ?? []);
    return {
      user, ready, expired,
      can: (...p) => p.every((x) => perms.has(x)),
      canAny: (...p) => p.some((x) => perms.has(x)),
      login: async (username, password) => {
        const me = await api<Me>("/auth/login", { body: { username, password }, silent401: true });
        setUser(me);
        setExpired(false);
        return me;
      },
      logout: async () => {
        try {
          await api("/auth/logout", { method: "POST", silent401: true });
        } finally {
          setUser(null);
        }
      },
      refresh, setUser,
    };
  }, [user, ready, expired, refresh]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth outside AuthProvider");
  return v;
}
