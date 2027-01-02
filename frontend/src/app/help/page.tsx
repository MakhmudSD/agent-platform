import Link from "next/link";
import { PublicPage } from "@/components/PublicPage";
import cases from "@/content/expense-demo.json";

export const metadata = { title: "AI workflow guide | AX Platform" };

export default function HelpPage() {
  const [standard, exception] = cases;
  return (
    <PublicPage>
      <p className="mb-2 text-sm font-semibold text-accent-dark">Workflow guide</p>
      <h1 className="text-3xl font-semibold tracking-tight">How a shared AI workflow works</h1>
      <p className="mt-3 max-w-2xl text-text-secondary">
        AX supports a chat-driven AI workflow and a separate rules-based expense module. In the AI workflow, an automated agent prepares the proposal and one authorized person makes the decision.
      </p>
      <ol className="mt-6 max-w-2xl list-decimal space-y-3 pl-6">
        <li><strong>Intake:</strong> describe an internal request in ordinary language. The agent asks for any missing required fields.</li>
        <li><strong>Policy research:</strong> retrieve relevant company policy passages and evaluate the request against them.</li>
        <li><strong>Draft and route:</strong> prepare a structured request and select exactly one standard approver or specialist reviewer.</li>
        <li><strong>Human checkpoint:</strong> the graph pauses; a routed decider reviews the conversation, evidence and draft in their own authorized account. The original requester retains the same run.</li>
        <li><strong>Resume and record:</strong> a human approval or rejection resumes the graph and records the result. No autonomous purchase or payment.</li>
      </ol>
      <div className="mt-5 flex flex-wrap gap-4 text-sm font-semibold text-accent-dark"><Link href="/demo" className="underline">Explore the shared workflow demo</Link><Link href="/workspace?legacy=1" prefetch={false} className="underline">Open AI workflows</Link></div>
      <h2 className="mt-8 text-xl font-semibold">Separate expense pre-approval workflow</h2>
      <p className="mt-2 text-sm text-text-secondary">The deterministic conference/training approval module uses a separate routing and state machine.</p>
      <ol className="mt-6 max-w-2xl list-decimal space-y-4 pl-6">
        <li><strong>Employee submits a request.</strong> Enter a title, amount, date, cost center, and business purpose. AI can suggest fields from a description, but it is optional. Review the fields before submitting.</li>
        <li><strong>The policy determines the route.</strong> {standard.evidence.excerpt} {exception.evidence.excerpt} The request shows its policy section and version.</li>
        <li><strong>People make the decision.</strong> Finance documents an exception when required and hands it to the Budget Owner. The Budget Owner can approve, decline, or return it with a reason. If the employee revises the amount, AX checks the policy again and may send it back through Finance.</li>
        <li><strong>The decision stays on the request.</strong> AX records the actions, reasons, and the amount and policy used at each submission. Pre-approval does not buy a ticket or send money.</li>
      </ol>
      <p className="mt-7">
        <Link className="inline-block rounded-lg bg-accent px-4 py-2.5 text-sm font-semibold text-white" href="/demo/expenses">Explore the recorded expense walkthrough</Link>
      </p>
    </PublicPage>
  );
}
