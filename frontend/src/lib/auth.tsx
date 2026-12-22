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
    // Allow time for a free-tier service to wake up, but never leave the shell
    // blank indefinitely. An abort is a connection failure, not a logout.
    const timeout = window.setTimeout(() => controller.abort(), 60_000);
    api.me(controller.signal).then((user) => {
      if (active) setSession({ status: "signed-in", user });
    }).catch((error: unknown) => {
      if (active) setSession({
        status: error instanceof ApiError && error.status === 401 ? "signed-out" : "unavailable",
        user: null,
      });
    }).finally(() => window.clearTimeout(timeout));
    return () => {
      active = false;
      window.clearTimeout(timeout);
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
