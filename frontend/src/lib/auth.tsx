"use client";

import { createContext, useContext, useEffect, useState } from "react";
import { api, ApiError, type AuthUser } from "@/lib/api";

type Session =
  | { status: "loading" | "signed-out" | "unavailable"; user: null }
  | { status: "signed-in"; user: AuthUser };

type AuthContextValue = Session & {
  loading: boolean;
  retrySession: () => void;
  logout: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [session, setSession] = useState<Session>({ status: "loading", user: null });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    let retryTimer: number | undefined;
    // One total startup budget, including the single retry of the read-only
    // session probe. Do not add background polling or retry auth writes.
    const finish = (value: Session) => {
      if (!active) return;
      window.clearTimeout(timeout);
      if (retryTimer !== undefined) window.clearTimeout(retryTimer);
      setSession(value);
    };
    const timeout = window.setTimeout(() => {
      controller.abort();
      finish({ status: "unavailable", user: null });
    }, 60_000);
    function checkSession(retryAllowed: boolean) {
      api.me(controller.signal).then((user) => {
        if (!controller.signal.aborted) finish({ status: "signed-in", user });
      }).catch((error: unknown) => {
        if (!active || controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 401) {
          finish({ status: "signed-out", user: null });
          return;
        }
        const transient = error instanceof TypeError ||
          error instanceof ApiError && [502, 503, 504].includes(error.status);
        if (retryAllowed && transient) {
          retryTimer = window.setTimeout(() => checkSession(false), 5_000);
        } else {
          finish({ status: "unavailable", user: null });
        }
      });
    }
    checkSession(true);
    return () => {
      active = false;
      window.clearTimeout(timeout);
      if (retryTimer !== undefined) window.clearTimeout(retryTimer);
      controller.abort();
    };
  }, [attempt]);

  function retrySession() {
    setSession({ status: "loading", user: null });
    setAttempt((value) => value + 1);
  }

  async function logout() {
    await api.logout();
    setSession({ status: "signed-out", user: null });
  }

  return (
    <AuthContext.Provider value={{ ...session, loading: session.status === "loading", retrySession, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within an AuthProvider");
  return ctx;
}
