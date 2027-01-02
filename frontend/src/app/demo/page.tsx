import Link from "next/link";
import { PublicPage } from "@/components/PublicPage";
import { WorkflowReplay } from "@/components/WorkflowReplay";

export const metadata = { title: "Shared AI workflow demo | AX Platform" };

export default function DemoPage() {
  return (
    <PublicPage wide>
      <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div className="max-w-3xl">
          <p className="mb-2 text-xs font-semibold uppercase tracking-widest text-accent-dark">Interactive recorded replay · no account required</p>
          <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">One request. One shared workflow.</h1>
          <p className="mt-2 text-sm leading-relaxed text-text-secondary sm:text-base">
            Follow a saved conversation: the workflow collects a missing date, retrieves company policy, then pauses until an authorized person decides. The model responses were scripted for this synthetic backend test.
          </p>
        </div>
        <Link href="/workspace?legacy=1" prefetch={false} className="rounded-lg border border-control bg-surface px-4 py-2.5 text-sm font-semibold text-accent-dark hover:bg-accent-tint">Open signed-in AI workflows →</Link>
      </div>
      <WorkflowReplay />
      <section className="mt-5 grid gap-3 sm:grid-cols-2">
        <div className="rounded-xl border border-hairline bg-surface p-4">
          <h2 className="font-semibold">What runs in the authenticated workspace?</h2>
          <p className="mt-1 text-sm leading-relaxed text-text-secondary">The LangGraph workflow persists the conversation and its checkpoint, routes to one authorized decider, pauses for approval, and resumes after the human response. The requester and routed role see the same run ID; private sessions remain role-gated.</p>
          <Link href="/help" className="mt-3 inline-block text-sm font-semibold text-accent-dark underline">Read the workflow guide</Link>
        </div>
        <div className="rounded-xl border border-hairline bg-surface p-4">
          <h2 className="font-semibold">Separate policy-controlled expense workflow</h2>
          <p className="mt-1 text-sm leading-relaxed text-text-secondary">A structured conference/training pre-approval module uses versioned policy to route Finance exceptions to a Budget Owner. It is a separate engine, not a second reviewer in this AI run.</p>
          <Link href="/demo/expenses" className="mt-3 inline-block text-sm font-semibold text-accent-dark underline">See the recorded expense walkthrough</Link>
        </div>
      </section>
    </PublicPage>
  );
}
