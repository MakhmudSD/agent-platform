import Link from "next/link";
import { PublicPage } from "@/components/PublicPage";

export default function Home() {
  return (
    <PublicPage>
      <p className="mb-2 text-sm font-semibold text-accent-dark">Conference and training pre-approval</p>
      <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Expense approvals, from request to decision</h1>
      <p className="mt-3 max-w-2xl text-text-secondary">Employees request a purchase before they book it. AX applies a versioned policy to route the request, and a Budget Owner makes the final decision.</p>
      <ol className="mt-7 grid gap-3 sm:grid-cols-3">
        {[
          ["1. Request", "An employee enters the cost, date, and business reason."],
          ["2. Route", "Requests up to $3,000 go to the Budget Owner. Above $3,000, Finance documents an exception first."],
          ["3. Decide", "The Budget Owner approves, declines, or asks for changes. AX records the decision and its reason."],
        ].map(([name, body]) => <li key={name} className="rounded-xl border border-hairline bg-surface p-4"><h2 className="font-semibold">{name}</h2><p className="mt-1 text-sm text-text-secondary">{body}</p></li>)}
      </ol>
      <div className="mt-7 flex flex-wrap items-center gap-4 text-sm font-semibold">
        <Link className="rounded-lg bg-accent px-4 py-2.5 text-white" href="/demo">Explore the sample walkthrough</Link>
        <Link className="text-accent-dark underline" href="/workspace" prefetch={false}>Open workspace</Link>
      </div>
      <p className="mt-3 text-sm text-text-secondary">The walkthrough is read-only, uses sample data, and does not need an account.</p>
    </PublicPage>
  );
}
