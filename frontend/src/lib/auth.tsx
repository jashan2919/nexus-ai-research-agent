import { useQueryClient } from "@tanstack/react-query";
import { createContext, use, useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, setAuthToken, setUnauthorizedHandler } from "./api";
import type { TokenResponse, User } from "./types";

/**
 * Session storage (not localStorage): the token lives only for this tab's session, which limits
 * how long a leaked token is useful. Tokens are short-lived JWTs issued by the API; the backend
 * never sends provider API keys to the browser.
 */
const STORAGE_KEY = "nexus.session";

interface StoredSession {
  token: string;
  expiresAt: number;
  user: User;
}

interface AuthContextValue {
  user: User | null;
  ready: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, fullName: string) => Promise<void>;
  /** Start a temporary demo workspace with sample documents: no sign-up, no API key. */
  startDemo: () => Promise<void>;
  logout: (reason?: string) => void;
  notice: string | null;
  clearNotice: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function readSession(): StoredSession | null {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as StoredSession;
    if (!parsed.token || parsed.expiresAt <= Date.now()) {
      sessionStorage.removeItem(STORAGE_KEY);
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [session, setSession] = useState<StoredSession | null>(() => {
    const s = readSession();
    setAuthToken(s?.token ?? null);
    return s;
  });
  const [ready, setReady] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const logout = useCallback(
    (reason?: string) => {
      sessionStorage.removeItem(STORAGE_KEY);
      setAuthToken(null);
      setSession(null);
      queryClient.clear();
      if (reason) setNotice(reason);
    },
    [queryClient],
  );

  const accept = useCallback((res: TokenResponse) => {
    const next: StoredSession = { token: res.access_token, expiresAt: Date.now() + res.expires_in * 1000, user: res.user };
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    setAuthToken(next.token);
    setSession(next);
    setNotice(null);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => logout("Your session expired. Please sign in again."));
    return () => setUnauthorizedHandler(null);
  }, [logout]);

  // Validate a restored session once, and sign out automatically when the token expires.
  useEffect(() => {
    if (!session) {
      setReady(true);
      return;
    }
    let cancelled = false;
    api.auth
      .me()
      .then((user) => {
        if (!cancelled) setSession((s) => (s ? { ...s, user } : s));
      })
      .catch(() => undefined)
      .finally(() => !cancelled && setReady(true));
    const reason = session.user.is_demo ? "Your demo workspace has expired and was deleted." : "Your session expired. Please sign in again.";
    const timer = setTimeout(() => logout(reason), Math.max(0, session.expiresAt - Date.now()));
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
    // Re-run only when the token changes (user-profile refreshes must not reset the timer).
  }, [session?.token]);

  const value = useMemo<AuthContextValue>(
    () => ({
      user: session?.user ?? null,
      ready,
      login: async (email, password) => accept(await api.auth.login(email, password)),
      register: async (email, password, fullName) => accept(await api.auth.register(email, password, fullName)),
      startDemo: async () => accept(await api.auth.startDemo()),
      logout,
      notice,
      clearNotice: () => setNotice(null),
    }),
    [session, ready, accept, logout, notice],
  );
  return <AuthContext value={value}>{children}</AuthContext>;
}

export function useAuth(): AuthContextValue {
  const ctx = use(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
