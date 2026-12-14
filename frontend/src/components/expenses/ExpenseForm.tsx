"use client";

import { useState } from "react";
import { Icon } from "@/components/Icon";
import { api, ExpenseDetails } from "@/lib/api";

const EMPTY: ExpenseDetails = {
  kind: "conference", title: "", amount: "", event_date: "", cost_center: "", justification: "",
};
const INPUT = "min-w-0 w-full rounded-lg border border-hairline bg-surface px-2.5 py-2 text-base text-ink md:text-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent";

export function ExpenseForm({ initial = EMPTY, onSubmit }: {
  initial?: ExpenseDetails;
  onSubmit: (details: ExpenseDetails) => Promise<void>;
}) {
  const [draft, setDraft] = useState(initial);
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [suggesting, setSuggesting] = useState(false);
  const [error, setError] = useState("");
  const [feedback, setFeedback] = useState("");

  function edit<K extends keyof ExpenseDetails>(field: K, value: ExpenseDetails[K]) {
    setDraft((previous) => ({ ...previous, [field]: value }));
  }

  async function suggest() {
    setSuggesting(true);
    setError("");
    setFeedback("");
    try {
      const proposed = await api.suggestExpense(description.trim());
      setDraft((previous) => ({ ...previous, ...proposed }));
      setFeedback(Object.keys(proposed).length ? "Suggestions added. Confirm each detail before submitting." : "Enter the request details below.");
    } catch (error) {
      setError(error instanceof Error ? error.message : "Suggestions are unavailable. Enter the details below.");
    } finally {
      setSuggesting(false);
    }
  }

  return (
    <form className="space-y-3" onSubmit={async (e) => {
      e.preventDefault();
      setBusy(true);
      setError("");
      try {
        await onSubmit(draft);
      } catch (error) {
        setError(error instanceof Error ? error.message : "The expense could not be submitted.");
      } finally {
        setBusy(false);
      }
    }}>
      <fieldset className="space-y-3 disabled:opacity-70" disabled={busy || suggesting}>
        {!initial.title && (
          <details className="rounded-lg border border-hairline bg-app px-3 py-2">
            <summary className="cursor-pointer text-sm font-medium text-ink">Suggest fields from a description</summary>
            <label htmlFor="expense-description" className="mt-2 block text-sm font-medium text-ink">Describe your purchase</label>
            <textarea id="expense-description" rows={2} maxLength={1800} className={`${INPUT} mt-2 resize-y`}
              value={description} onChange={(e) => setDescription(e.target.value)}
              placeholder="An $850 conference ticket for the Platform team…" />
            <button type="button" onClick={suggest} disabled={description.trim().length < 8}
              className="mt-2 inline-flex items-center gap-1.5 rounded-md px-1 py-1 text-sm font-semibold text-accent-dark disabled:opacity-50">
              <Icon name="auto_awesome" size={16} /> {suggesting ? "Drafting…" : "Suggest details"}
            </button>
            {feedback && <p role="status" className="mt-2 text-sm text-text-secondary">{feedback}</p>}
          </details>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="grid gap-1.5 text-sm font-medium text-ink">
            Expense type
            <select className={INPUT} value={draft.kind} onChange={(e) => edit("kind", e.target.value === "training" ? "training" : "conference")}>
              <option value="conference">Conference</option>
              <option value="training">Training</option>
            </select>
          </label>
          <label className="grid gap-1.5 text-sm font-medium text-ink">
            Amount (USD)
            <input className={INPUT} type="number" step=".01" min=".01" max="99999999.99" required value={draft.amount}
              onChange={(e) => edit("amount", e.target.value)} />
          </label>
          <label className="grid gap-1.5 text-sm font-medium text-ink sm:col-span-2">
            Event or course name
            <input className={INPUT} required maxLength={120} value={draft.title} onChange={(e) => edit("title", e.target.value)} />
          </label>
          <label className="grid gap-1.5 text-sm font-medium text-ink">
            Event date
            <input className={INPUT} type="date" required value={draft.event_date} onChange={(e) => edit("event_date", e.target.value)} />
          </label>
          <label className="grid gap-1.5 text-sm font-medium text-ink">
            Cost center
            <input className={INPUT} maxLength={40} required value={draft.cost_center} onChange={(e) => edit("cost_center", e.target.value)} />
          </label>
          <label className="grid gap-1.5 text-sm font-medium text-ink sm:col-span-2">
            Business purpose
            <textarea className={`${INPUT} resize-y`} maxLength={1500} required rows={2} value={draft.justification}
              onChange={(e) => edit("justification", e.target.value)} />
          </label>
        </div>
      </fieldset>
      {error && <p role="alert" className="text-sm text-warning-strong">{error}</p>}
      <button className="rounded-lg bg-accent px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-60"
        disabled={busy || suggesting}>
        {busy ? "Submitting…" : initial.title ? "Resubmit request" : "Submit for review"}
      </button>
    </form>
  );
}
