"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const TOKEN_KEY = "ql_access_token";

export type AuthUser = { user_id: string; email: string };

type AuthState = {
  user: AuthUser | null;
  accessToken: string | null;
  ready: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  authHeaders: () => Record<string, string>;
  refreshAccess: () => Promise<string | null>;
};

const AuthContext = createContext<AuthState | null>(null);

async function readDetail(res: Response): Promise<string> {
  const body: unknown = await res.json().catch(() => null);
  if (typeof body === "object" && body !== null && "detail" in body) {
    const d = (body as { detail: unknown }).detail;
    return typeof d === "string" ? d : JSON.stringify(d);
  }
  return res.statusText;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [accessToken, setAccessToken] = useState<string | null>(null);
  const [ready, setReady] = useState(false);

  const persistToken = useCallback((token: string | null) => {
    setAccessToken(token);
    if (token) sessionStorage.setItem(TOKEN_KEY, token);
    else sessionStorage.removeItem(TOKEN_KEY);
  }, []);

  const fetchMe = useCallback(async (token: string) => {
    const res = await fetch(`${API_URL}/auth/me`, {
      headers: { Authorization: `Bearer ${token}` },
      credentials: "include",
    });
    if (!res.ok) throw new Error(await readDetail(res));
    const data = (await res.json()) as AuthUser;
    setUser(data);
  }, []);

  const refreshAccess = useCallback(async () => {
    const res = await fetch(`${API_URL}/auth/refresh`, {
      method: "POST",
      credentials: "include",
    });
    if (!res.ok) {
      persistToken(null);
      setUser(null);
      return null;
    }
    const data = (await res.json()) as { access_token: string };
    persistToken(data.access_token);
    try {
      await fetchMe(data.access_token);
    } catch {
      persistToken(null);
      setUser(null);
      return null;
    }
    return data.access_token;
  }, [fetchMe, persistToken]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const stored = sessionStorage.getItem(TOKEN_KEY);
      try {
        if (stored) {
          persistToken(stored);
          await fetchMe(stored);
        } else {
          await refreshAccess();
        }
      } catch {
        try {
          await refreshAccess();
        } catch {
          persistToken(null);
          setUser(null);
        }
      } finally {
        if (!cancelled) setReady(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [fetchMe, persistToken, refreshAccess]);

  const login = useCallback(
    async (email: string, password: string) => {
      const res = await fetch(`${API_URL}/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ email, password }),
      });
      if (!res.ok) throw new Error(await readDetail(res));
      const data = (await res.json()) as { access_token: string };
      persistToken(data.access_token);
      await fetchMe(data.access_token);
    },
    [fetchMe, persistToken],
  );

  const register = useCallback(
    async (email: string, password: string) => {
      const res = await fetch(`${API_URL}/auth/register`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ email, password }),
      });
      if (!res.ok) throw new Error(await readDetail(res));
      await login(email, password);
    },
    [login],
  );

  const logout = useCallback(async () => {
    if (accessToken) {
      await fetch(`${API_URL}/auth/logout`, {
        method: "POST",
        headers: { Authorization: `Bearer ${accessToken}` },
        credentials: "include",
      }).catch(() => undefined);
    }
    persistToken(null);
    setUser(null);
  }, [accessToken, persistToken]);

  const authHeaders = useCallback((): Record<string, string> => {
    if (!accessToken) return {};
    return { Authorization: `Bearer ${accessToken}` };
  }, [accessToken]);

  const value = useMemo(
    () => ({
      user,
      accessToken,
      ready,
      login,
      register,
      logout,
      authHeaders,
      refreshAccess,
    }),
    [user, accessToken, ready, login, register, logout, authHeaders, refreshAccess],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}