"use client";

import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { ExpenseWorkspace } from "@/components/expenses/ExpenseWorkspace";
import { LegacyChatWorkspace } from "@/components/LegacyChatWorkspace";

function WorkspaceEntry() {
  const params = useSearchParams();
  return params.has("run") || params.has("draft") || params.get("legacy") === "1" ? <LegacyChatWorkspace /> : <ExpenseWorkspace />;
}

export default function Home() {
  return (
    <Suspense>
      <WorkspaceEntry />
    </Suspense>
  );
}
