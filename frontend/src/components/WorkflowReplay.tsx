"use client";

import { useState } from "react";
import evidence from "@/content/workflow-evaluation.json";
import replay from "@/content/workflow-role-replay.json";

const roles = [
  { id: "requester", label: "Employee" },
  { id: "approver", label: "Budget Owner" },
  { id: "reviewer", label: "Finance" },
  { id: "admin", label: "Admin" },
] as const;
type Role = (typeof roles)[number]["id"];
const amount = new Intl.NumberFormat("en-US", {style:"currency", currency:"USD"}).format(replay.draft.amount);

function EmployeeMessage({text}: {text: string}) {
  return <div className="ml-auto max-w-[92%] sm:max-w-[80%]">
    <p className="mb-1 text-right text-xs font-semibold text-text-secondary">Employee</p>
    <p className="rounded-2xl rounded-tr-sm bg-accent-dark px-4 py-3 text-sm leading-relaxed text-white">{text}</p>
  </div>;
}

export function WorkflowReplay() {
  const [stage, setStage] = useState<0 | 3 | 4>(0);
  const [role, setRole] = useState<Role>("requester");
  const visible = role === "requester" || role === "admin" || (role === "approver" && stage >= 3);
  const selectedRole = roles.find((r) => r.id === role)!;
  const status = stage === 0 ? "Collecting details" : stage === 3 ? "Awaiting approval" : "Approved";
  const step = stage === 0 ? 1 : stage === 3 ? 2 : 3;
  function reset() { setStage(0); setRole("requester"); }

  return (
    <section aria-label="Shared workflow replay" className="mx-auto max-w-4xl overflow-hidden rounded-2xl border border-control bg-surface shadow-panel">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline px-4 py-3 sm:px-6">
        <div><p className="text-xs font-semibold text-accent-dark">RECORDED TEST · MODEL SCRIPTED</p><h2 className="mt-1 text-lg font-semibold">Conference expense request</h2><p className="mt-1 text-xs text-text-secondary">Case AX-DEMO-042 · read-only replay</p></div>
        <button type="button" onClick={reset} className="rounded-lg border border-control px-3 py-2 text-xs font-semibold text-accent-dark hover:bg-app">Restart demo</button>
      </header>
      <div className="grid md:grid-cols-[minmax(0,1fr)_15rem]">
        <div className="min-w-0 p-4 sm:p-6">
          <div aria-live="polite" className="mb-4 flex flex-wrap items-center justify-between gap-2"><p className="text-sm font-semibold">{selectedRole.label} view</p><span className="rounded-full bg-accent-tint px-3 py-1 text-xs font-semibold text-accent-dark">{visible ? status : "No assigned request"}</span></div>
          {!visible ? <div className="rounded-xl border border-hairline bg-app p-4"><p className="font-semibold">Not visible to this role</p><p className="mt-2 text-sm text-text-secondary">{role === "reviewer" ? "Assigned to Budget Owner, not Finance." : "Not yet sent for approval."}</p><button type="button" onClick={() => setRole("requester")} className="mt-3 rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-white">Return to Employee</button></div> : <>
            <div aria-label="Recorded conversation" className="space-y-5 rounded-xl bg-app p-3 sm:p-4">
              <EmployeeMessage text={replay.message} />
              <div className="flex max-w-[92%] items-start gap-2 sm:max-w-[83%]"><span aria-hidden="true" className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-ink text-xs font-semibold text-white">AI</span><div className="min-w-0"><p className="mb-1 text-xs font-semibold text-text-secondary">AI assistant · scripted</p><p className="rounded-2xl rounded-tl-sm border border-hairline bg-white px-4 py-3 text-sm leading-relaxed text-ink">{replay.question}</p><div className="mt-2 inline-block rounded-full bg-[#FFF2D9] px-2.5 py-1 text-xs font-semibold text-[#81521F]">Missing date</div></div></div>
              {stage >= 3 && <>
                <EmployeeMessage text={replay.followup} />
                <article aria-label="Recorded tool action" className="ml-10 rounded-xl border border-hairline bg-white p-3"><p className="text-xs font-semibold uppercase tracking-wide text-accent-dark">AI · tool result</p><p className="mt-1 text-sm font-semibold">Company policy retrieved</p><p className="mt-1 text-xs text-text-secondary">2 policy matches · Request prepared</p><details className="mt-2 text-xs"><summary className="cursor-pointer font-semibold text-accent-dark">Show policy evidence</summary><code className="mt-2 block break-all rounded bg-ink p-2 text-white">{replay.tool}(top_k={replay.topK})</code><div className="mt-2 space-y-2">{replay.citations.map((citation) => <div key={citation.title}><p className="font-semibold text-text-secondary">{citation.title}</p><blockquote className="mt-1 border-l-2 border-accent pl-2 leading-relaxed">{citation.excerpt}</blockquote></div>)}</div></details></article>
                <article className="ml-10 rounded-xl border border-control bg-accent-tint p-3"><p className="text-xs font-semibold uppercase tracking-wide text-accent-dark">{stage === 3 ? "Human approval required" : "Approval recorded"}</p><p className="mt-1 text-sm font-semibold">{stage === 3 ? "Budget Owner must decide" : "Approved · workflow finalized"}</p><p className="mt-1 text-xs text-text-secondary">{stage === 3 ? "AI pauses here." : "Same request · no further model calls."}</p></article>
              </>}
            </div>
            <div aria-label="Replay controls" className="mt-4">
              {stage === 0 && role === "requester" && <div className="flex flex-col gap-2 sm:flex-row"><div className="flex min-w-0 flex-1 items-center rounded-lg border border-control bg-white px-3 py-2.5 text-sm text-ink">{replay.followup}</div><button type="button" onClick={() => setStage(3)} className="rounded-lg bg-accent px-4 py-3 text-sm font-semibold text-white">Send saved reply →</button></div>}
              {stage === 3 && role === "requester" && <button type="button" onClick={() => setRole("approver")} className="w-full rounded-lg bg-accent px-4 py-3 text-sm font-semibold text-white">Open Budget Owner view →</button>}
              {stage === 3 && role === "approver" && <button type="button" onClick={() => { setStage(4); setRole("requester"); }} className="w-full rounded-lg bg-accent px-4 py-3 text-sm font-semibold text-white">Replay test approval →</button>}
              {stage === 4 && <p className="rounded-lg border border-control bg-accent-tint p-3 text-center text-sm font-semibold text-accent-dark">✓ Approved — employee can see the decision.</p>}
              {role === "admin" && stage < 4 && <p className="text-sm text-text-secondary">Read-only preview.</p>}
              <p className="mt-2 text-xs text-text-secondary">Saved replies only. No live chat or new approvals.</p>
            </div>
          </>}
        </div>
        <aside className="border-t border-hairline bg-card p-4 md:border-l md:border-t-0 sm:p-5" aria-label="Request status">
          <p className="text-xs font-semibold uppercase tracking-wide text-text-secondary">Step {step} of 3</p>
          <ol className="mt-3 flex flex-wrap gap-2 md:flex-col">
            {["Request", "Human review", "Complete"].map((item,i) => <li key={item} aria-current={i+1===step?"step":undefined} className={`flex items-center gap-2 text-xs font-semibold ${i+1<=step?"text-accent-dark":"text-text-secondary"}`}><span className={`grid h-6 w-6 shrink-0 place-items-center rounded-full border border-control ${i+1===step?"bg-accent text-white":i+1<step?"bg-accent-tint":"bg-surface"}`}>{i+1<step?"✓":i+1}</span>{item}</li>)}
          </ol>
          {visible && <div className="mt-5 rounded-xl border border-hairline bg-surface p-3"><p className="text-xs font-semibold text-text-secondary">Request</p><p className="mt-1 text-sm font-semibold">{replay.draft.category}</p><p className="mt-2 text-xl font-semibold">{amount}</p><dl className="mt-3 space-y-2 text-xs"><div><dt className="text-text-secondary">Date</dt><dd className="font-medium">{stage===0?"Missing":replay.draft.date}</dd></div><div><dt className="text-text-secondary">Cost center</dt><dd className="font-medium">{replay.draft.cost_center}</dd></div><div><dt className="text-text-secondary">Decision</dt><dd className="font-medium">{stage===0?"Not sent":stage===3?"Budget Owner": "Approved"}</dd></div></dl></div>}
        </aside>
      </div>
      <details className="border-t border-hairline bg-card px-4 py-3 sm:px-6">
        <summary className="cursor-pointer text-sm font-semibold text-accent-dark">Preview other roles</summary>
        <p className="mt-2 text-xs text-text-secondary">Synthetic roles only. No sign-in or changes to permissions.</p>
        <div role="group" aria-label="Preview a role" className="mt-3 flex flex-wrap gap-2">
          {roles.map((person) => <button key={person.id} type="button" aria-pressed={role===person.id} onClick={() => setRole(person.id)} className={`rounded-lg border px-3 py-2 text-xs font-semibold ${role===person.id?"border-accent bg-accent-tint text-accent-dark":"border-control bg-white"}`}>{person.label}</button>)}
        </div>
      </details>
      <details className="border-t border-hairline bg-card px-4 py-4 sm:px-5">
        <summary className="cursor-pointer text-sm font-semibold text-accent-dark">Technical evidence & model evaluation</summary>
        <p className="mt-3 text-sm leading-relaxed text-text-secondary">This interactive view presents a recorded January 2, 2027 test using the actual FastAPI routes, role authentication, LangGraph and disposable PostgreSQL. The model transport was scripted; no provider calls or production data. The test verified {replay.checks} HTTP checks, {replay.checkpoints} persisted checkpoints before approval, and {replay.before} scripted model calls before and {replay.after} total after approval. The public preview is read-only, and the chat text/draft/citations come from saved synthetic API responses.</p>
        <p className="mt-3 text-sm font-semibold">Separate historical real-model evaluation · December 14, 2026</p>
        <p className="mt-1 text-xs text-text-secondary">The original model evaluation tested the same request type, but its synthetic approval was supplied by the evaluation harness and is not the role-authentication test above. These measurements are from that separate run.</p>
        <dl className="mt-3 grid gap-2 rounded-xl border border-hairline bg-surface p-3 text-sm sm:grid-cols-2">
          <div><dt className="text-xs text-text-secondary">Model</dt><dd className="font-medium">{evidence.model}</dd></div>
          <div><dt className="text-xs text-text-secondary">Recorded outcome</dt><dd className="font-medium">{evidence.finalStatus} · expected state and fields matched</dd></div>
          <div><dt className="text-xs text-text-secondary">Structure validation</dt><dd className="font-medium">{evidence.schemaAccepted}/{evidence.schemaObserved} accepted · {evidence.generationAttempts} generations</dd></div>
          <div><dt className="text-xs text-text-secondary">Recorded token counts</dt><dd className="font-medium">{evidence.inputTokens.toLocaleString("en-US")} input · {evidence.outputTokens.toLocaleString("en-US")} output</dd></div>
          <div><dt className="text-xs text-text-secondary">Latency without quota pacing</dt><dd className="font-medium">{(evidence.latencyExcludingPacingMs / 1000).toFixed(2)} s · controlled test, not production</dd></div>
          <div><dt className="text-xs text-text-secondary">Excluded quota pacing</dt><dd className="font-medium">{(evidence.pacingMs / 1000).toFixed(2)} s</dd></div>
        </dl>
        <p className="mt-3 text-xs text-text-secondary">No live model, backend write or new approval occurs in this preview.</p>
      </details>
    </section>
  );
}
