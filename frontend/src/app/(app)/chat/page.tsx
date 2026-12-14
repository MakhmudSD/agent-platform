import { Suspense } from "react";
import { LegacyChatWorkspace } from "@/components/LegacyChatWorkspace";

export default function Chat() {
  return (
    <Suspense>
      <LegacyChatWorkspace standalone />
    </Suspense>
  );
}
