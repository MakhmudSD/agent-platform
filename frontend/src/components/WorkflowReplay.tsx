"use client";

import { useState } from "react";
import evidence from "@/content/workflow-evaluation.json";
import replay from "@/content/workflow-role-replay.json";

const stages = [
  { title: "Collect the request", subtitle: "Intake · manager", status: "Gathering", node: "intake" },
  { title: "Check company policy", subtitle: "Policy research · retrieval", status: "Retrieving", node: "policy_research" },
  { title: "Prepare the proposal", subtitle: "Structured fields · routing", status: "Drafting", node: "draft / escalation_routing" },
  { title: "Wait for human decision", subtitle: "Approval summary · checkpoint", status: "Awaiting approval", node: "interrupt_for_approval" },
  { title: "Record the outcome", subtitle: "Resume · audit", status: "Finalized", node: "apply_approval" },
] as const;

const roles = [
  { id: "requester", label: "Employee", short: "Requester" },
  { id: "approver", label: "Budget Owner", short: "Routed approver" },
  { id: "reviewer", label: "Finance", short: "Unrouted reviewer" },
  { id: "admin", label: "Admin", short: "Oversight preview" },
] as const;
type Role = (typeof roles)[number]["id"];

const fields = [
  ["Category", replay.draft.category],
  ["Amount", new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(replay.draft.amount)],
  ["Needed on", replay.draft.date],
  ["Cost center", replay.draft.cost_center],
  ["Business purpose", replay.draft.justification],
];

export function WorkflowReplay() {
  const [stage, setStage] = useState(0);
  const [role, setRole] = useState<Role>("requester");
  const [approvalReplayed, setApprovalReplayed] = useState(false);
  const [furthest, setFurthest] = useState(0);
  function advanceTo(next: number) { setStage(next); setFurthest((seen) => Math.max(seen, next)); }
  const visible = role === "requester" || role === "admin" || (role === "approver" && stage >= 3);
  const selectedRole = roles.find((r) => r.id === role)!;
  const current = stages[stage];

  return (
    <section aria-label="Shared workflow replay" className="overflow-hidden rounded-2xl border border-control bg-surface shadow-panel">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-hairline bg-ink px-4 py-4 text-white sm:px-5">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2 text-xs text-white/70">
            <span className="rounded-full bg-white/15 px-2 py-1 font-medium text-white">RECORDED BACKEND SESSION</span>
            <span>Case AX-DEMO-042 · scripted model · synthetic data</span>
          </div>
          <h2 className="mt-2 text-lg font-semibold">Replay a real backend session</h2>
        </div>
        <button type="button" onClick={() => { setStage(0); setRole("requester"); setApprovalReplayed(false); setFurthest(0); }} className="rounded-lg border border-white/30 px-3 py-2 text-sm font-semibold hover:bg-white/10">Replay from start</button>
      </div>
      <div className="border-b border-hairline bg-card px-4 py-3 sm:px-5">
        <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-text-secondary">Preview a role</p>
        <div role="group" aria-label="Preview a role" className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {roles.map((person) => (
            <button key={person.id} type="button" aria-pressed={role === person.id} onClick={() => setRole(person.id)}
              className={`min-w-0 rounded-xl border px-3 py-2 text-left transition focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent ${role === person.id ? "border-accent bg-accent-tint text-accent-dark" : "border-hairline bg-surface hover:border-control"}`}>
              <span className="block text-sm font-semibold">{person.label}</span>
              <span className="block text-xs text-text-secondary">{person.short}</span>
            </button>
          ))}
        </div>
        <p className="mt-2 text-xs text-text-secondary">Role switching is a demonstration only: no sign-in, private records or permission changes.</p>
      </div>
      <div className="grid lg:grid-cols-[minmax(0,1.45fr)_minmax(18rem,1fr)]">
        <div className="min-w-0 border-b border-hairline p-4 sm:p-5 lg:border-b-0 lg:border-r">
          <div aria-live="polite" className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-text-secondary">{selectedRole.label} view · step {stage + 1} of {stages.length}</p>
              <h3 className="mt-1 text-xl font-semibold">{visible ? role === "requester" ? "Conversation with workflow agent" : "Shared conversation & decision" : "No request in this role's queue"}</h3>
            </div>
            {visible && <span className={`rounded-full px-3 py-1.5 text-xs font-semibold ${stage === 3 ? "bg-[#FFF2D9] text-[#81521F]" : "bg-accent-tint text-accent-dark"}`}>{current.status}</span>}
          </div>
          {!visible ? (
            <div className="rounded-xl border border-hairline bg-app p-5">
              <p className="font-semibold">Not visible to this role</p>
              <p className="mt-2 text-sm text-text-secondary">{role === "reviewer" ? "This example is routed to the Budget Owner, not the specialist reviewer." : "A Budget Owner only sees routed runs once submitted for a decision."}</p>
              <button type="button" onClick={() => setRole("requester")} className="mt-4 rounded-lg border border-control bg-surface px-3 py-2 text-sm font-semibold text-accent-dark">Return to Employee preview</button>
            </div>
          ) : (
            <>
              <div aria-label="Recorded conversation" className="space-y-4 rounded-xl border border-hairline bg-app p-3 sm:p-4">
                <div className="ml-6 sm:ml-14">
                  <p className="mb-1 text-right text-xs font-semibold text-text-secondary">Employee · recorded message</p>
                  <p className="rounded-2xl rounded-tr-sm border border-control bg-surface p-3 text-sm leading-relaxed">{replay.message}</p>
                </div>
                <div className="mr-6 flex min-w-0 items-start gap-2 sm:mr-14">
                  <span aria-hidden="true" className="grid h-8 w-8 shrink-0 place-items-center rounded-xl bg-accent text-xs font-semibold text-white">AX</span>
                  <div className="min-w-0">
                    <p className="mb-1 text-xs font-semibold text-accent-dark">Intake agent · scripted response</p>
                    <p className="rounded-2xl rounded-tl-sm border border-hairline bg-surface p-3 text-sm leading-relaxed">{replay.question}</p>
                    <p className="mt-1.5 text-xs text-text-secondary">Extracted fields indicate the required date is missing.</p>
                  </div>
                </div>
                {stage >= 1 && <>
                  <div className="ml-6 sm:ml-14"><p className="mb-1 text-right text-xs font-semibold text-text-secondary">Employee · recorded follow-up</p><p className="rounded-2xl rounded-tr-sm border border-control bg-surface p-3 text-sm leading-relaxed">{replay.followup}</p></div>
                  <article aria-label="Recorded tool action" className="rounded-xl border border-hairline bg-surface p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2"><p className="text-xs font-semibold uppercase tracking-wide text-accent-dark">Agent action · policy research</p><span className="rounded-full bg-accent-tint px-2 py-1 text-xs font-medium text-accent-dark">2 matches</span></div>
                    <code className="mt-2 block break-all rounded-lg bg-ink p-2 text-xs text-white">{replay.tool}(top_k={replay.topK})</code>
                    <details className="mt-2 text-xs"><summary className="cursor-pointer font-semibold text-accent-dark">Inspect the actual retrieved policy excerpts</summary><div className="mt-2 space-y-2">{replay.citations.map((citation) => <div key={citation.title}><p className="font-semibold text-text-secondary">{citation.title}</p><blockquote className="mt-1 border-l-2 border-accent pl-2 leading-relaxed">{citation.excerpt}</blockquote></div>)}</div></details>
                  </article>
                </>}
                {stage >= 2 && <article className="rounded-xl border border-hairline bg-surface p-3"><p className="text-xs font-semibold uppercase tracking-wide text-accent-dark">Agent action · draft and route</p><p className="mt-1 text-sm font-medium">Structured request prepared</p><p className="mt-1 text-xs text-text-secondary">Recorded routing reason: {replay.routing} · Budget Owner</p></article>}
                {stage >= 3 && <article className="rounded-xl border border-control bg-accent-tint p-4"><p className="text-xs font-semibold uppercase tracking-wide text-accent-dark">{stage === 3 ? "Human checkpoint" : "Recorded test outcome"}</p><p className="mt-2 font-semibold">{stage === 3 ? "Routed to Budget Owner for a decision" : "Approved · workflow finalized"}</p><p className="mt-1 text-sm leading-relaxed text-text-secondary">{stage === 3 ? "The saved run paused. A separate signed-in Budget Owner saw the same request." : "A separate Budget Owner test account approved this same run through the API. No further model calls or purchase occurred."}</p>{stage === 3 && role === "admin" && <p className="mt-2 text-xs font-medium">Public oversight only; the real admin account has separate privileges.</p>}</article>}
              </div>
              <div aria-label="Replay composer" className="mt-4 rounded-xl border border-control bg-surface p-3">
                <p className="text-xs font-semibold text-text-secondary">Replay controls · saved messages only</p>
                {stage === 0 && role === "requester" && <div className="mt-2 flex flex-wrap items-center gap-2"><div className="min-w-0 flex-1 rounded-lg bg-app px-3 py-2.5 text-sm text-ink">{replay.followup}</div><button type="button" onClick={() => advanceTo(1)} className="rounded-lg bg-accent px-3 py-2.5 text-sm font-semibold text-white">Replay saved reply →</button></div>}
                {stage === 1 && role === "requester" && <button type="button" onClick={() => advanceTo(2)} className="mt-2 rounded-lg bg-accent px-3 py-2.5 text-sm font-semibold text-white">Continue to recorded proposal →</button>}
                {stage === 2 && role === "requester" && <button type="button" onClick={() => advanceTo(3)} className="mt-2 rounded-lg bg-accent px-3 py-2.5 text-sm font-semibold text-white">Replay human checkpoint →</button>}
                {stage === 3 && role === "requester" && <button type="button" onClick={() => setRole("approver")} className="mt-2 rounded-lg bg-accent px-3 py-2.5 text-sm font-semibold text-white">See Budget Owner view →</button>}
                {stage === 3 && role === "approver" && <button type="button" onClick={() => { setApprovalReplayed(true); advanceTo(4); }} className="mt-2 rounded-lg bg-accent px-3 py-2.5 text-sm font-semibold text-white">Replay test approval</button>}
                {stage === 4 && <p className="mt-2 text-sm font-medium text-accent-dark">Replay completed. The original workflow record is unchanged.</p>}
                {role === "admin" && stage < 4 && <p className="mt-2 text-sm text-text-secondary">Read-only preview; return to Employee or Budget Owner to continue.</p>}
                <p className="mt-2 text-xs text-text-secondary">This is not a live chat. Free-text messages and new approvals are unavailable; no model or backend calls are made.</p>
              </div>
            </>
          )}
        </div>
        <aside className="min-w-0 bg-card p-4 sm:p-5" aria-label="Workflow steps and request state">
          <p className="text-xs font-semibold uppercase tracking-wider text-text-secondary">Workflow progress</p>
          <ol className="mt-3 space-y-1">
            {stages.map((item, index) => (
              <li key={item.node}><button type="button" aria-current={stage === index ? "step" : undefined} onClick={() => setStage(index)} disabled={index > furthest || (index === 4 && !approvalReplayed)}
                className={`flex w-full items-center gap-2 rounded-lg border p-2 text-left disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent ${index === stage ? "border-accent bg-white" : "border-transparent hover:bg-surface"}`}>
                <span aria-hidden="true" className={`grid h-6 w-6 shrink-0 place-items-center rounded-full text-xs font-semibold ${index < stage ? "bg-accent-tint text-accent-dark" : index === stage ? "bg-accent text-white" : "border border-control bg-surface text-text-secondary"}`}>{index < stage ? "✓" : index + 1}</span>
                <span className="min-w-0"><span className="block text-xs font-semibold">{item.title}</span><span className="block text-xs text-text-secondary">{item.subtitle}</span></span>
              </button></li>
            ))}
          </ol>
          {visible && <div className="mt-4 rounded-xl border border-hairline bg-surface p-3">
            <div className="flex flex-wrap items-center justify-between gap-2"><h4 className="text-sm font-semibold">{stage < 2 ? "Extracted request fields" : "Recorded structured proposal"}</h4><span className="text-xs font-medium text-accent-dark">{stage === 0 ? "1 required field missing" : "Complete"}</span></div>
            <dl className="mt-3 space-y-2 text-sm">{fields.map(([label,value]) => <div key={label} className="grid grid-cols-[6rem_minmax(0,1fr)] gap-2"><dt className="text-xs text-text-secondary">{label}</dt><dd className="break-words text-xs font-medium">{stage === 0 && label === "Needed on" ? <span className="rounded bg-[#FFF2D9] px-2 py-1 text-[#81521F]">Missing date</span> : value}</dd></div>)}</dl>
          </div>}
          {visible && <div className="mt-3 rounded-xl border border-hairline bg-surface p-3"><h4 className="text-sm font-semibold">Recorded execution history</h4><ol className="mt-2 space-y-1 text-xs text-text-secondary">{["Request submitted · intake requested missing detail", "Employee clarified date · policy retrieval returned two matches", "Structured draft prepared · standard review route", "Approval requested · run paused at persisted checkpoint", "Budget Owner approved · same run finalized"].slice(0,stage+1).map((event) => <li key={event}>✓ {event}</li>)}</ol></div>}
          <div className="mt-3 rounded-xl border border-hairline bg-app p-3 text-xs text-text-secondary"><p className="font-semibold text-ink">Execution boundary</p><p className="mt-1">The authorized human decision is required before the run can finish. Role switching only reveals the saved synthetic record.</p></div>
        </aside>
      </div>
      <details className="border-t border-hairline bg-card px-4 py-4 sm:px-5">
        <summary className="cursor-pointer text-sm font-semibold text-accent-dark">Evidence · same-run API test and separate Gemini evaluation</summary>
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
