"use client";

import { useEffect, useState } from "react";
import { statusLabels } from "@/components/expenses/expenseDisplay";
import { api, type ExpenseBacklogRow } from "@/lib/api";

const BACKLOG_DISPLAY_LIMIT = 100; // Matches the bounded admin API response.

function stageAge(timestamp: string, now: number): string {
  const hours = Math.floor(Math.max(0, now - Date.parse(timestamp)) / 3_600_000);
  if (hours < 1) return "Less than 1 hour";
  if (hours < 24) return `${hours}h`;
  return `${Math.floor(hours / 24)}d ${hours % 24}h`;
}

export default function ExpenseBacklog() {
  const [rows, setRows] = useState<ExpenseBacklogRow[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [reload, setReload] = useState(0);
  const [observedAt, setObservedAt] = useState(0);

  useEffect(() => {
    let active = true;
    api.getExpenseBacklog().then((data) => {
      if (!active) return;
      setRows(data);
      setObservedAt(Date.now());
    }).catch(() => {
      if (active) setFailed(true);
    });
    return () => { active = false; };
  }, [reload]);

  const loading = !failed && rows === null;

  function refresh() {
    if (loading) return;
    setRows(null);
    setFailed(false);
    setReload((value) => value + 1);
  }

  return (
    <div className="p-5 sm:p-8">
      <h1 className="text-2xl font-semibold">Expense backlog</h1>
      <p className="mt-2 max-w-2xl text-sm text-text-secondary">
        Up to 100 unresolved requests, oldest known stage first; unknown ages appear last. The responsible role is the queue that can act next, not an individual assignment.
        Stage age starts at the last verified transition into the current stage. If the saved history cannot prove the start time, the age is unknown. There are no automatic reminders.
      </p>
      <button type="button" className="my-4 rounded-md border border-hairline px-3 py-2 text-sm font-semibold disabled:opacity-60" onClick={refresh} disabled={loading}>
        {failed ? "Try again" : "Refresh backlog"}
      </button>
      {failed && <p role="alert" className="text-sm text-warning-strong">Couldn’t load the expense backlog.</p>}
      {loading && <p role="status" className="text-sm text-text-secondary">Loading backlog…</p>}
      {rows && rows.length >= BACKLOG_DISPLAY_LIMIT && (
        <p role="status" className="mb-4 rounded-lg border border-hairline bg-surface px-3 py-2 text-sm text-text-secondary">
          Showing 100 unresolved requests. Other unresolved requests, including those with unknown stage age, may not be shown.
        </p>
      )}
      {rows?.length === 0 && <p className="text-sm text-text-secondary">No unresolved requests.</p>}
      {rows && rows.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-hairline">
          <table className="w-full whitespace-nowrap text-left text-sm">
            <caption className="sr-only">Unresolved expense requests</caption>
            <thead className="border-b border-hairline"><tr>
              {["Request", "Current stage", "Responsible role", "Stage age", "Stage entered"].map((label) => <th key={label} scope="col" className="px-3 py-2 font-semibold">{label}</th>)}
            </tr></thead>
            <tbody className="divide-y divide-hairline">{rows.map((row) => <tr key={row.id}>
              <th scope="row" className="px-3 py-2 font-semibold">{row.title}<span className="block font-normal text-text-secondary">{row.requester}</span></th>
              <td className="px-3 py-2">{statusLabels[row.stage]}</td>
              <td className="px-3 py-2">{row.responsible_role}</td>
              <td className="px-3 py-2">{row.stage_entered_at ? stageAge(row.stage_entered_at, observedAt) : "Unknown"}</td>
              <td className="px-3 py-2">{row.stage_entered_at ? <time dateTime={row.stage_entered_at}>{new Date(row.stage_entered_at).toLocaleString()}</time> : "Unknown"}</td>
            </tr>)}</tbody>
          </table>
        </div>
      )}
    </div>
  );
}
