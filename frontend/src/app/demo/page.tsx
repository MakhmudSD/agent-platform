import Link from "next/link";
import { PublicPage } from "@/components/PublicPage";
import { WorkflowReplay } from "@/components/WorkflowReplay";

export const metadata = { title: "Shared AI workflow demo | AX Platform" };

export default function DemoPage() {
  return (
    <PublicPage wide>
      <div className="mx-auto mb-5 max-w-4xl">
        <p className="mb-2 text-xs font-semibold uppercase tracking-widest text-accent-dark">No-account demo</p>
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">AI prepares requests. People approve.</h1>
        <p className="mt-2 text-sm text-text-secondary sm:text-base">Watch the agent turn an employee message into an approval-ready request.</p>
      </div>
      <WorkflowReplay />
      <div className="mx-auto mt-4 flex max-w-4xl flex-wrap items-center gap-x-5 gap-y-2 text-sm font-semibold text-accent-dark">
        <Link href="/workspace?legacy=1" prefetch={false} className="underline">Sign in to AI workspace (account required)</Link>
        <Link href="/help" className="underline">Workflow guide</Link>
        <Link href="/demo/expenses" className="underline">See the recorded expense walkthrough</Link>
      </div>
    </PublicPage>
  );
}
