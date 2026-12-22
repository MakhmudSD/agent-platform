import Link from "next/link";
import { PublicPage } from "@/components/PublicPage";
import cases from "@/content/expense-demo.json";

export const metadata = { title: "Expense workflow guide | AX Platform" };

export default function HelpPage() {
  const [standard, exception] = cases;
  return (
    <PublicPage>
      <p className="mb-2 text-sm font-semibold text-accent-dark">Workflow guide</p>
      <h1 className="text-3xl font-semibold tracking-tight">How expense pre-approval works</h1>
      <p className="mt-3 max-w-2xl text-text-secondary">
        AX routes conference and training requests before anyone books or buys. A policy makes the routing decision; people make the approval decision.
      </p>
      <ol className="mt-6 max-w-2xl list-decimal space-y-4 pl-6">
        <li><strong>Employee submits a request.</strong> Enter a title, amount, date, cost center, and business purpose. AI can suggest fields from a description, but it is optional. Review the fields before submitting.</li>
        <li><strong>The policy determines the route.</strong> {standard.evidence.excerpt} {exception.evidence.excerpt} The request shows its policy section and version.</li>
        <li><strong>People make the decision.</strong> Finance documents an exception when required and hands it to the Budget Owner. The Budget Owner can approve, decline, or return it with a reason. If the employee revises the amount, AX checks the policy again and may send it back through Finance.</li>
        <li><strong>The decision stays on the request.</strong> AX records the actions, reasons, and the amount and policy used at each submission. Pre-approval does not buy a ticket or send money.</li>
      </ol>
      <p className="mt-7">
        <Link className="inline-block rounded-lg bg-accent px-4 py-2.5 text-sm font-semibold text-white" href="/demo">Explore the read-only walkthrough</Link>
      </p>
    </PublicPage>
  );
}
