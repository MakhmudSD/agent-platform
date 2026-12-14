// Shared source of truth for "where is this run in its lifecycle," mirroring
// backend/app/db/models.py's RunStatus enum exactly. Both the sidebar's
// mini progress bars and the detail view's Agent/Human bar read from here so
// they can never disagree about what stage a status maps to.
export const RUN_STAGES = ["gathering", "retrieving", "drafting", "awaiting_approval", "finalized"] as const;
export type RunStage = (typeof RUN_STAGES)[number];

// "rejected" isn't in RUN_STAGES (it's a terminal outcome, not a stage) but
// it ends the pipeline the same way "finalized" does, so it maps to the same
// terminal index.
export function stageIndexForStatus(status: string | null | undefined): number {
  if (!status) return 0;
  if (status === "rejected") return RUN_STAGES.length - 1;
  const idx = RUN_STAGES.indexOf(status as RunStage);
  return idx === -1 ? 0 : idx;
}

export function isTerminalStatus(status: string | null | undefined): boolean {
  return status === "finalized" || status === "rejected" || status === "stopped";
}

// A run's persisted `status` only advances once a WS "result" event lands
// (one full turn), but the backend fires node_started events for every
// intermediate node in between (policy_research, draft, ...) via the same
// socket. Without this, the progress bar would sit frozen on the old status
// for the entire time a turn is processing, even though RunProgress's own
// live-node label is visibly moving. This maps the currently-active node to
// the stage it's advancing toward so the bar moves in step with that label.
const NODE_TO_STAGE: Partial<Record<string, number>> = {
  policy_research: 1,
  draft: 2,
  // Both run after draft, before status flips to awaiting_approval -- they
  // advance toward stage 3, same as interrupt_for_approval. Missing these
  // left the progress strip frozen on "drafting" while the live-node label
  // above it correctly said "Deciding who should review this" / "Preparing
  // the decision brief" -- a visible contradiction on screen.
  escalation_routing: 3,
  approval_summary: 3,
  interrupt_for_approval: 3,
  apply_approval: 4,
};

export function currentStageIndex(status: string | null | undefined, liveNode: string | null): number {
  const base = stageIndexForStatus(status);
  const live = liveNode ? NODE_TO_STAGE[liveNode] : undefined;
  return live !== undefined ? Math.max(base, live) : base;
}

// Human-readable label for whichever node is live right now -- shown in the
// compact status line above a conversation, and as the "agent is working"
// line while a turn is still processing.
export const NODE_LABELS: Record<string, string> = {
  manager: "Deciding next step",
  intake: "Gathering request details",
  await_message: "Waiting on you",
  policy_research: "Checking company policy",
  draft: "Drafting the request",
  escalation_routing: "Deciding who should review this",
  approval_summary: "Preparing the decision brief",
  interrupt_for_approval: "Waiting on a decision",
  apply_approval: "Applying decision",
};
