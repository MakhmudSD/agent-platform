import Link from "next/link";
import { PublicPage } from "@/components/PublicPage";
import cases from "@/content/expense-demo.json";

export const metadata = { title: "Sample expense walkthrough | AX Platform" };

const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

const labels: Record<string, string> = {
  approved: "Approved",
  declined: "Declined",
  changes_requested: "Returned for changes",
  finance: "Sent to Finance",
  budget_owner: "Sent to the Budget Owner",
};

export default function DemoPage() {
  return (
    <PublicPage>
      <p className="mb-2 text-sm font-semibold text-accent-dark">Read-only demo · Sample data</p>
      <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">One cent changes the approval route</h1>
      <p className="mt-3 max-w-2xl text-text-secondary">
        Compare a standard request, a Finance exception, and a revised expense to see how the policy decides who reviews next.
        No sign-in is needed. This is a recording of real AX API responses from an isolated PostgreSQL test with synthetic accounts. The test used manual entry and deterministic policy rules, not Gemini.
      </p>
      <div className="mt-7 grid items-start gap-4 md:grid-cols-2">
        {cases.map((item) => (
          <article key={item.id} aria-labelledby={item.id} className={`min-w-0 rounded-xl border border-hairline bg-surface p-5 ${item.id === "revision" ? "md:col-span-2" : ""}`}>
            <p className="text-sm font-semibold text-accent-dark">{item.id === "revision" ? "Requested changes, then routed to Finance" : item.route === "finance" ? "Finance first" : "Budget Owner first"}</p>
            <h2 id={item.id} className="mt-2 text-lg font-semibold">{item.title}</h2>
            <p className="mt-1 text-2xl font-semibold tabular-nums">{money.format(Number(item.amount))}{"revised_amount" in item && ` → ${money.format(Number(item.revised_amount))}`}</p>
            <section className="mt-4 rounded-lg bg-app p-3">
              <h3 className="text-sm font-semibold">{item.id === "revision" ? "Policy at first submission" : "Why it took this route"}</h3>
              <p className="mt-1 text-xs text-text-secondary">Section {item.evidence.section} · v{item.evidence.version} · {item.evidence.title}</p>
              <blockquote className="mt-2 border-l-2 border-accent pl-3 text-sm">{item.evidence.excerpt}</blockquote>
            </section>
            <details className="mt-4 rounded-lg border border-hairline p-3">
              <summary className="cursor-pointer text-sm font-semibold">View recorded decision history</summary>
              <ol className="mt-3 space-y-3 text-sm">
                {item.history.map((event, index) => (
                  <li key={index} className="border-l border-hairline pl-3">
                    <p className="font-semibold">{event.actor}: {labels[event.status]}</p>
                    {"amount" in event && event.amount && <p className="mt-1 text-text-secondary">{money.format(Number(event.amount))} · Policy section {event.section}</p>}
                    {event.note && <p className="mt-1 text-text-secondary">{event.note}</p>}
                  </li>
                ))}
              </ol>
              {item.blocked_attempt && <p className="mt-3 text-sm text-text-secondary">
                Before Finance handed it off, the Budget Owner tried to approve version {item.blocked_attempt.at_version}.
                The API returned {item.blocked_attempt.http_status} and did not expose the request to that role.
              </p>}
            </details>
          </article>
        ))}
      </div>
      <p className="mt-6 max-w-2xl text-sm text-text-secondary">
        Finance can clear an exception, but the Budget Owner still makes the final decision.
        The signed-in workflow records each action and rationale. <Link className="font-semibold text-accent-dark underline" href="/help">Read the workflow guide</Link>.
      </p>
    </PublicPage>
  );
}
