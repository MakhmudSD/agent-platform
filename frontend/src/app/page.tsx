import Link from "next/link";
import { PublicPage } from "@/components/PublicPage";

export default function Home() {
  return (
    <PublicPage wide>
      <section className="grid items-center gap-6 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,0.9fr)]">
        <div>
          <p className="mb-3 text-xs font-semibold uppercase tracking-widest text-accent-dark">AI automation · human control</p>
          <h1 className="max-w-xl text-4xl font-semibold leading-tight tracking-tight sm:text-5xl">Automate internal work. Keep people in control.</h1>
          <p className="mt-4 max-w-xl text-base leading-relaxed text-text-secondary">AX turns employee requests into structured, policy-backed decisions. AI gathers details and prepares a proposal; the authorized person reviews it. One persistent run keeps the conversation, evidence, approval and outcome together.</p>
          <div className="mt-6 flex flex-wrap items-center gap-3 text-sm font-semibold">
            <Link className="rounded-lg bg-accent px-4 py-3 text-white hover:bg-accent-dark" href="/demo">Explore shared workflow demo →</Link>
            <Link className="rounded-lg border border-control bg-surface px-4 py-3 text-accent-dark hover:bg-accent-tint" href="/workspace?legacy=1" prefetch={false}>Open AI workflows</Link>
          </div>
          <p className="mt-3 text-xs text-text-secondary">Interactive public preview, no account or live model requests needed.</p>
        </div>
        <div className="rounded-2xl border border-control bg-surface p-5 shadow-panel sm:p-6">
          <div className="flex flex-wrap justify-between gap-2">
            <p className="text-xs font-semibold uppercase tracking-widest text-text-secondary">Illustrative run</p>
            <span className="rounded-full bg-[#FFF2D9] px-2 py-1 text-xs font-semibold text-[#81521F]">Awaiting approval</span>
          </div>
          <h2 className="mt-2 text-xl font-semibold">Internal request · AX-DEMO-042</h2>
          <ol className="mt-5 space-y-3">
            {[
              ["01", "Employee", "Describes the request", "bg-accent-tint text-accent-dark"],
              ["02", "AI workflow", "Intake → policy retrieval → proposal", "bg-accent-tint text-accent-dark"],
              ["03", "Authorized reviewer", "Makes the final approval decision", "bg-[#FFF2D9] text-[#81521F]"],
              ["04", "Shared run", "Persists decision and audit context", "bg-app text-text-secondary"],
            ].map(([num, title, desc, color]) => (
              <li key={num} className="flex items-center gap-3 rounded-xl border border-hairline bg-card p-3">
                <span className={`grid h-9 w-9 shrink-0 place-items-center rounded-xl font-mono text-xs font-semibold ${color}`}>{num}</span>
                <div><p className="text-sm font-semibold">{title}</p><p className="mt-0.5 text-sm text-text-secondary">{desc}</p></div>
              </li>
            ))}
          </ol>
        </div>
      </section>
      <section className="mt-8 grid gap-3 sm:grid-cols-2">
        <article className="rounded-xl border border-hairline bg-surface p-5">
          <p className="text-xs font-semibold uppercase tracking-wide text-accent-dark">Agent workflow</p>
          <h2 className="mt-2 text-xl font-semibold">From chat to authorized decision</h2>
          <p className="mt-2 text-sm leading-relaxed text-text-secondary">LangGraph orchestrates AI intake, policy search, drafting and routing, pauses for a person, then resumes. Requesters and routed deciders share the relevant case through separate authenticated accounts.</p>
          <Link href="/demo" className="mt-4 inline-block text-sm font-semibold text-accent-dark underline">Inspect a sample run</Link>
        </article>
        <article className="rounded-xl border border-hairline bg-surface p-5">
          <p className="text-xs font-semibold uppercase tracking-wide text-accent-dark">Separate rules-based workflow</p>
          <h2 className="mt-2 text-xl font-semibold">Conference and training pre-approval</h2>
          <p className="mt-2 text-sm leading-relaxed text-text-secondary">A dedicated module handles structured expenses and uses versioned policy to route Finance exceptions through a Budget Owner, with a decision history.</p>
          <div className="mt-4 flex flex-wrap gap-4 text-sm font-semibold text-accent-dark">
            <Link href="/demo/expenses" className="underline">Recorded expense walkthrough</Link>
            <Link href="/workspace" prefetch={false} className="underline">Open expense approvals</Link>
          </div>
        </article>
      </section>
    </PublicPage>
  );
}
