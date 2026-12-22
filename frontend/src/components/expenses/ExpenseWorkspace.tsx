"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Icon } from "@/components/Icon";
import { ExpenseDetail } from "./ExpenseDetail";
import { ExpenseForm } from "./ExpenseForm";
import { money, statusLabels } from "./expenseDisplay";
import { api, type Expense, type ExpenseDetails, type ExpenseRecord } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export function ExpenseWorkspace() {
  const router = useRouter();
  const params = useSearchParams();
  const selectedId = params.get("expense");
  const creating = params.get("new") === "expense";
  const { user, loading } = useAuth();
  const [records, setRecords] = useState<Expense[] | null>(null);
  const [record, setRecord] = useState<ExpenseRecord | null>(null);
  const [queueError, setQueueError] = useState("");
  const [detailError, setDetailError] = useState("");
  const [message, setMessage] = useState("");
  const [reload, setReload] = useState(0);
  const submission = useRef<{ id: string; details: string } | null>(null);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, router, user]);

  useEffect(() => {
    if (!user) return;
    let current = true;
    let latestRequest = 0;
    async function updateQueue() {
      const request = ++latestRequest;
      try {
        const items = await api.listExpenses();
        if (current && request === latestRequest) {
          setRecords(items);
          setQueueError("");
        }
      } catch {
        if (current && request === latestRequest) setQueueError("Could not refresh requests. Try again.");
      }
    }
    updateQueue();
    window.addEventListener("focus", updateQueue);
    return () => { current = false; window.removeEventListener("focus", updateQueue); };
  }, [user, reload]);

  useEffect(() => {
    if (!user || !selectedId) return;
    let current = true;
    setDetailError("");
    api.getExpense(selectedId).then((item) => {
      if (current) setRecord(item);
    }).catch(() => {
      if (current) setDetailError("This request is unavailable or has moved to another queue.");
    });
    return () => { current = false; };
  }, [user, selectedId, reload]);

  if (!user) return null;
  const employee = user.role === "requester";
  const finance = user.role === "reviewer";
  const selected = record?.id === selectedId ? record : null;
  const waiting = finance ? "finance" : "budget_owner";
  const pending = records?.filter((item) => item.status === waiting) ?? [];
  const list = employee ? records ?? [] : pending;
  const title = employee ? "My requests" : finance ? "Policy exceptions" : "Needs my decision";
  const intro = employee ? "Request pre-approval for a conference or training purchase."
    : finance ? "Record how an exception should be handled before budget review."
    : "Decide on conference and training expenses assigned to your queue.";

  function changed(item: ExpenseRecord) {
    setRecord(item);
    setReload((value) => value + 1);
    window.dispatchEvent(new Event("notifications:changed"));
  }

  async function submit(details: ExpenseDetails) {
    const snapshot = JSON.stringify(details);
    if (submission.current?.details !== snapshot) submission.current = { id: crypto.randomUUID(), details: snapshot };
    const item = await api.createExpense(submission.current.id, details);
    submission.current = null;
    changed(item);
    router.replace(`/workspace?expense=${item.id}`);
  }

  const hasDetail = Boolean(creating || selectedId);

  return (
    <main className="min-w-0 flex-1 overflow-y-auto bg-app text-ink">
      <div className="mx-auto max-w-6xl px-3.5 pb-6 pt-3 sm:px-5 md:pt-5 lg:px-6">
        <header className="mb-4 flex min-h-10 flex-wrap items-center justify-between gap-x-3 gap-y-2 pl-12 md:pl-0">
          <div className="min-w-0">
            <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">{title}</h1>
            <p className="mt-0.5 text-sm text-text-secondary">{intro}</p>
          </div>
          {employee && !creating && (
            <button className={`min-h-10 items-center gap-1.5 rounded-lg bg-accent px-3 text-sm font-semibold text-white ${hasDetail ? "hidden lg:inline-flex" : "inline-flex"}`}
              onClick={() => { setMessage(""); router.push("/workspace?new=expense"); }}>
              <Icon name="add" size={17} /> New expense
            </button>
          )}
        </header>
        {message && <p role="status" className="mb-4 rounded-lg bg-accent-tint px-4 py-3 text-sm text-accent-dark">{message}</p>}
        <div className="grid items-start gap-3 lg:grid-cols-[minmax(210px,272px)_minmax(0,1fr)]">
          <section aria-label={title} className={`overflow-hidden rounded-xl border border-hairline bg-surface ${hasDetail ? "hidden lg:block" : ""}`}>
            <div className="flex items-center justify-between gap-2 border-b border-hairline px-3 py-2">
              <h2 className="font-semibold">{employee ? "Requests" : "Queue"} {records && !queueError && <span className="ml-1 text-sm font-normal text-text-tertiary">{list.length}</span>}</h2>
              <button className="flex h-8 w-8 items-center justify-center rounded-md text-text-secondary hover:bg-neutral-fill"
                type="button" aria-label="Refresh requests" onClick={() => setReload((value) => value + 1)}>
                <Icon name="refresh" size={17} />
              </button>
            </div>
            {queueError && <p role="alert" className="p-4 text-sm text-warning-strong">
              {queueError}{list.length > 0 && " Showing the last loaded requests."}
            </p>}
            {!records && !queueError && <p role="status" className="p-4 text-sm text-text-secondary">Loading requests…</p>}
            {records && !queueError && list.length === 0 && <p className="p-4 text-sm text-text-secondary">{employee ? "Your submitted expenses will appear here." : "Your queue is clear."}</p>}
            <ul className="divide-y divide-hairline">
              {list.map((item) => (
                <li key={item.id}>
                  <button type="button" aria-current={selectedId === item.id ? "true" : undefined}
                    className={`block w-full border-l-2 px-3 py-2.5 text-left hover:bg-app ${selectedId === item.id ? "border-accent bg-accent-tint" : "border-transparent"}`}
                    onClick={() => { setMessage(""); router.push(`/workspace?expense=${item.id}`); }}>
                    <span className="flex items-baseline justify-between gap-2">
                      <span className="truncate text-sm font-semibold">{item.details.title}</span>
                      <span className="shrink-0 text-sm font-medium tabular-nums">{money.format(Number(item.details.amount))}</span>
                    </span>
                    <span className="mt-1 block text-xs text-text-secondary">{employee ? statusLabels[item.status] : item.requester}</span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
          <section aria-label="Expense details" className={`min-w-0 overflow-hidden rounded-xl border border-hairline bg-surface ${hasDetail ? "" : "hidden lg:block"}`}>
            {hasDetail && (
              <button type="button" className="flex min-h-10 items-center gap-1.5 px-3 text-sm font-medium text-accent-dark lg:hidden"
                onClick={() => { submission.current = null; router.push("/workspace"); }}>
                <Icon name="arrow_back" size={16} /> Back to requests
              </button>
            )}
            {creating && employee ? (
              <div className="space-y-3 p-3.5 sm:p-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="text-xl font-semibold">New expense</h2>
                  <button className="text-sm font-medium text-text-secondary" onClick={() => { submission.current = null; router.push("/workspace"); }}>Cancel</button>
                </div>
                <ExpenseForm onSubmit={submit} />
              </div>
            ) : detailError && selectedId ? (
              <p role="alert" className="p-6 text-sm text-warning-strong">{detailError}</p>
            ) : selected ? (
              <ExpenseDetail key={`${selected.id}-${selected.version}`} record={selected} role={user.role}
                onRevise={async (details) => changed(await api.reviseExpense(selected.id, selected.version, details))}
                onDecide={async (action, note) => {
                  const result = await api.decideExpense(selected.id, selected.version, action, note);
                  changed(result);
                  if (action === "resolve_exception" || action === "request_changes") {
                    setMessage(action === "resolve_exception" ? "Exception recorded and sent to the budget owner." : "Request returned to the employee.");
                    router.replace("/workspace");
                  }
                }} />
            ) : (
              <div className="flex min-h-32 flex-col items-center justify-center gap-2 p-4 text-center">
                <span className="grid h-10 w-10 place-items-center rounded-xl bg-app text-accent-dark"><Icon name="receipt_long" size={20} /></span>
                <p className="text-sm font-medium text-text-secondary" role="status">
                  {selectedId ? "Loading expense…" : list.length ? "Select a request to open its details." : "No request selected"}
                </p>
              </div>
            )}
          </section>
        </div>
      </div>
    </main>
  );
}
