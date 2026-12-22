"use client";

import { useState } from "react";
import type { ExpenseAction, ExpenseDetails, ExpenseRecord, Role } from "@/lib/api";
import { ExpenseForm } from "./ExpenseForm";
import { money, statusLabels } from "./expenseDisplay";

const actionLabels = {
  submit: "Submitted for review",
  approve: "Approved",
  decline: "Declined",
  request_changes: "Requested changes",
  resolve_exception: "Finance exception cleared",
};

const SECONDARY = "rounded-lg border border-hairline px-3 py-2 text-sm font-medium text-ink disabled:opacity-50";

export function ExpenseDetail({ record, role, onDecide, onRevise }: {
  record: ExpenseRecord;
  role: Role;
  onDecide: (action: ExpenseAction, note?: string) => Promise<void>;
  onRevise: (details: ExpenseDetails) => Promise<void>;
}) {
  const [decision, setDecision] = useState<ExpenseAction | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const isBudgetOwner = role === "approver" && record.status === "budget_owner";
  const isFinance = role === "reviewer" && record.status === "finance";
  const { details, evidence } = record;
  const policyLabel = record.finance_note ? "Finance exception cleared"
    : evidence.outcome === "exception" ? "Finance exception required" : "Standard budget owner review";

  async function apply(action: ExpenseAction) {
    setBusy(true);
    setError("");
    try {
      await onDecide(action, note.trim());
    } catch (error) {
      setError(error instanceof Error ? error.message : "The decision could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="border-b border-hairline px-3.5 py-3 sm:px-5">
        <p className="text-sm font-medium text-accent-dark">{statusLabels[record.status]}</p>
        <h2 className="mt-1 break-words text-xl font-semibold tracking-tight text-ink">{details.title}</h2>
        <p className="mt-1 text-sm text-text-secondary">{record.requester} · {details.kind === "conference" ? "Conference" : "Training"}</p>
      </div>
      <div className="space-y-4 px-3.5 py-4 sm:px-5">
        {record.note && <p className="rounded-lg bg-[#F6EAE2] p-3 text-sm text-warning-strong">{record.note}</p>}
        {role === "requester" && record.status === "changes_requested" ? (
          <>
            <p className="text-sm text-text-secondary">Update the requested details and resubmit. AX checks the policy again and keeps the earlier decision in the history.</p>
            <ExpenseForm initial={details} onSubmit={onRevise} />
          </>
        ) : (
          <>
            <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              <div><dt className="text-xs text-text-tertiary">Requested</dt><dd className="mt-1 text-lg font-semibold text-ink">{money.format(Number(details.amount))}</dd></div>
              <div><dt className="text-xs text-text-tertiary">Event date</dt><dd className="mt-1 text-sm font-medium text-ink">{details.event_date}</dd></div>
              <div><dt className="text-xs text-text-tertiary">Cost center</dt><dd className="mt-1 break-words text-sm font-medium text-ink">{details.cost_center}</dd></div>
            </dl>
            <div>
              <h3 className="text-sm font-semibold text-ink">Business purpose</h3>
              <p className="mt-1 whitespace-pre-wrap break-words text-sm leading-relaxed text-text-secondary">{details.justification}</p>
            </div>
          </>
        )}
        <details className="rounded-xl border border-hairline bg-app p-3">
          <summary className="cursor-pointer text-sm font-semibold text-ink">
            {policyLabel}
          </summary>
          <p className="mt-3 text-xs text-text-secondary">{evidence.title} · § {evidence.section} · v{evidence.version}</p>
          <blockquote className="mt-2 border-l-2 border-accent pl-3 text-sm leading-relaxed text-ink">{evidence.excerpt}</blockquote>
        </details>
        {record.finance_note && (
          <div><h3 className="text-sm font-semibold text-ink">Finance rationale</h3><p className="mt-1 break-words text-sm text-text-secondary">{record.finance_note}</p></div>
        )}
        {isFinance && !decision && (
          <button className={SECONDARY} onClick={() => setDecision("resolve_exception")}>Clear exception and hand off</button>
        )}
        {isBudgetOwner && !decision && (
          <div className="flex flex-wrap gap-2">
            <button className="rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-white disabled:opacity-60"
              disabled={busy} onClick={() => apply("approve")}>Approve</button>
            <button className={SECONDARY} disabled={busy} onClick={() => setDecision("request_changes")}>Request changes</button>
            <button className={SECONDARY} disabled={busy} onClick={() => setDecision("decline")}>Decline</button>
          </div>
        )}
        {decision && (
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (note.trim()) apply(decision); }}>
            <label className="block text-sm font-semibold text-ink">
              {decision === "resolve_exception" ? "Finance rationale" : decision === "decline" ? "Reason for declining" : "What should the employee change?"}
              <textarea autoFocus required maxLength={1500} rows={3}
                className="mt-2 block w-full rounded-lg border border-hairline p-2.5 text-sm font-normal"
                value={note} onChange={(e) => setNote(e.target.value)} disabled={busy} />
            </label>
            <button disabled={busy || !note.trim()} className="rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-white disabled:opacity-60">
              {busy ? "Saving…" : decision === "resolve_exception" ? "Hand off to budget owner" : decision === "decline" ? "Decline request" : "Return to employee"}
            </button>
            <button type="button" disabled={busy} className={`ml-2 ${SECONDARY}`}
              onClick={() => { setDecision(null); setNote(""); setError(""); }}>Cancel</button>
          </form>
        )}
        {error && <p role="alert" className="text-sm text-warning-strong">{error}</p>}
        <section className="border-t border-hairline pt-4">
          <h3 className="text-sm font-semibold text-ink">Decision history</h3>
          <ol className="mt-3 space-y-3">
            {record.timeline.map((entry, index) => (
              <li key={`${entry.created_at}-${index}`} className="border-l border-hairline pl-3 text-sm">
                <p className="font-medium text-ink">{actionLabels[entry.action]} · {entry.actor}</p>
                <time className="text-xs text-text-tertiary" dateTime={entry.created_at}>{new Date(entry.created_at).toLocaleString()}</time>
                {entry.submitted_details && entry.policy_evidence && <p className="mt-1 text-text-secondary">
                  {money.format(Number(entry.submitted_details.amount))} · Policy § {entry.policy_evidence.section}, v{entry.policy_evidence.version}
                </p>}
                {entry.note && <p className="break-words text-text-secondary">{entry.note}</p>}
              </li>
            ))}
          </ol>
        </section>
      </div>
    </>
  );
}
