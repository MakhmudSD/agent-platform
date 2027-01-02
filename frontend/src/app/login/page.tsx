"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Logo } from "@/components/Logo";
import { api } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();

  const [mode, setMode] = useState<"login" | "signup">("login");
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    setError(null);
    setBusy(true);
    try {
      // Admin gets its own dedicated console (see app/admin/layout.tsx) --
      // sent straight there rather than into the requester/decider app,
      // which it doesn't otherwise use.
      const loggedIn = mode === "login" ? await api.login(email, password) : await api.signup(email, name, password);
      const next = new URLSearchParams(location.search).get("next");
      const workspace = next?.startsWith("/workspace?") ? "/workspace?" + new URLSearchParams(next.slice(11)).toString() : "/workspace";
      router.push(loggedIn.role === "admin" ? "/admin" : workspace);
    } catch (err: any) {
      setError(err.message || "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-paper px-4">
      <div className="w-full max-w-sm">
        <div className="flex flex-col items-center gap-2 mb-8">
          <Logo size={40} />
          <h1 className="text-lg font-semibold text-ink">AX Platform</h1>
          <p className="text-sm text-text-secondary">
            {mode === "login" ? "Sign in to continue" : "Create an account"}
          </p>
        </div>

        <section aria-label="Public demo" className="mb-4 rounded-xl border border-hairline bg-surface px-5 py-4">
          <p className="text-sm text-text-secondary">Inspect a shared AI workflow and its human decision boundary. No account needed.</p>
          <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2 text-sm font-semibold">
            <Link href="/demo" className="rounded-lg bg-accent px-3 py-2 text-white">Explore shared workflow demo</Link>
            <Link href="/help" className="text-accent-dark underline">Workflow guide</Link>
          </div>
        </section>

        <form onSubmit={handleSubmit} className="bg-panel border border-hairline rounded-xl shadow-sm p-6 space-y-4">
          {mode === "signup" && (
            <label className="block">
              <span className="block text-[10.5px] font-semibold uppercase tracking-wide text-text-tertiary mb-1">
                Name
              </span>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
                className="w-full text-sm rounded-md border border-hairline px-3 py-2 text-ink outline-none focus:border-ink-muted focus:ring-2 focus:ring-ink focus:ring-offset-2"
              />
            </label>
          )}

          <label className="block">
            <span className="block text-[10.5px] font-semibold uppercase tracking-wide text-text-tertiary mb-1">
              Email
            </span>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              className="w-full text-sm rounded-md border border-hairline px-3 py-2 text-ink outline-none focus:border-ink-muted focus:ring-2 focus:ring-ink focus:ring-offset-2"
            />
          </label>

          <label className="block">
            <span className="block text-[10.5px] font-semibold uppercase tracking-wide text-text-tertiary mb-1">
              Password
            </span>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              minLength={8}
              className="w-full text-sm rounded-md border border-hairline px-3 py-2 text-ink outline-none focus:border-ink-muted focus:ring-2 focus:ring-ink focus:ring-offset-2"
            />
          </label>

          {busy && <p role="status" className="text-xs text-text-secondary">The backend may be starting up after inactivity. Please allow up to a minute before trying again.</p>}

          {error && <p role="alert" className="text-xs text-warning-strong">{error}</p>}

          <button
            type="submit"
            disabled={busy}
            className="w-full py-2 rounded-md bg-ink text-white text-sm font-medium disabled:opacity-50"
          >
            {busy ? (mode === "login" ? "Connecting to workspace…" : "Creating account…") : mode === "login" ? "Sign in" : "Create account"}
          </button>
        </form>

        <p className="text-center text-xs text-text-secondary mt-4">
          {mode === "login" ? (
            <>
              Don't have an account?{" "}
              <button type="button" onClick={() => { setMode("signup"); setError(null); }} className="text-ink font-medium underline">
                Sign up
              </button>
            </>
          ) : (
            <>
              Already have an account?{" "}
              <button type="button" onClick={() => { setMode("login"); setError(null); }} className="text-ink font-medium underline">
                Sign in
              </button>
            </>
          )}
        </p>

        {mode === "signup" && (
          <p className="text-center text-[11px] text-text-tertiary mt-4">
            New accounts start as employees. Budget Owner and Finance access is assigned separately.
          </p>
        )}

        <p className="text-center text-[11px] text-text-tertiary mt-6">
          Demo environment · Sample data only
        </p>
        <p className="text-center text-[11px] text-text-tertiary mt-1">
          Sign in if you have an AX workspace account.
        </p>
      </div>
    </div>
  );
}
