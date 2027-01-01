export const API_ORIGIN = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
export const USE_API_PROXY = process.env.NEXT_PUBLIC_AX_API_PROXY === "true";
const API_BASE = USE_API_PROXY ? "/api/ax" : API_ORIGIN;

export type ClarifyingQuestionCard = { type: "clarifying_question"; question: string; field: string };
export type PolicyCitationCard = { type: "policy_citation"; title: string; excerpt: string };
export type PolicyRuleStatus = "passed" | "binding" | "outstanding";
export type PolicyRuleCard = { rule: string; status: PolicyRuleStatus; evidence: string; cap: number | null };
export type RoutedTo = "approver" | "reviewer";
export type RoutingDecision = {
  routed_to: RoutedTo;
  reviewer_category: string | null;
  reason: string;
  confidence: "high" | "medium" | "low";
  triggered_rule: string | null;
};
export type TranscriptEntry = { from: "requester" | "agent"; text: string };
export type ApprovalRequestCard = {
  type: "approval_request";
  draft: Record<string, any>;
  policy_citations: PolicyCitationCard[];
  policy_evaluation: PolicyRuleCard[];
  routing_decision: RoutingDecision | null;
  approval_summary: string | null;
  // Approver/Reviewer only -- the real conversation that produced this
  // draft, reconstructed from run_events (see transcriptFromEvents in
  // page.tsx). Undefined on the requester's own live card, since they
  // already watched it happen turn by turn.
  transcript?: TranscriptEntry[];
};
export type FinalConfirmationCard = { type: "final_confirmation"; status: "finalized" | "rejected"; draft: Record<string, any>; reason?: string | null };
export type TextCard = { type: "text"; content: string };

export type Card = ClarifyingQuestionCard | ApprovalRequestCard | FinalConfirmationCard | TextCard;

export type RunResponse = { run_id: string; status: string; card: Card };

export type NotificationType = "needs_approval" | "needs_review" | "approved" | "rejected" | "changes_requested" | "feedback_reply";
export type Notification = {
  id: string;
  run_id: string;
  message: string;
  type: NotificationType | null;
  read: boolean;
  created_at: string;
  workflow_type?: string;
};

export type VisitorActivity = {
  enabled: boolean; retention_days: number; limit: number; daily_count: number; daily_limit: number;
  events: { occurred_at: string; page: "/" | "/demo"; referral: string; country: null; network_prefix: null }[];
};

export type Role = "requester" | "approver" | "reviewer" | "admin";
export type AuthUser = { id: string; email: string; name: string; role: Role };

// Display-only relabeling -- "requester" is the real permission role
// everywhere in the code (routing guards, backend checks), this is purely
// what shows up in the UI so it reads like a job function, not a queue name.
export const ROLE_LABELS: Record<Role, string> = {
  requester: "Employee",
  approver: "Budget owner",
  reviewer: "Finance",
  admin: "Admin",
};

export type AdminUser = { id: string; email: string; name: string; role: Role; created_at: string };

export type AdminFeedback = {
  id: string;
  run_id: string;
  rating: boolean;
  note: string | null;
  created_at: string;
  rater_name: string;
  rater_role: Role;
  run_status: string;
  run_requester_name: string;
  run_category: string | null;
  admin_reply: string | null;
  admin_reply_at: string | null;
};

export type Folder = { id: string; name: string; created_at: string; run_count: number };

export type ExpenseStatus = "budget_owner" | "finance" | "changes_requested" | "approved" | "declined";
export type ExpenseAction = "approve" | "decline" | "request_changes" | "resolve_exception";
export type ExpenseDetails = {
  kind: "conference" | "training";
  title: string;
  amount: string;
  event_date: string;
  cost_center: string;
  justification: string;
};
export type Expense = {
  id: string;
  requester: string;
  status: ExpenseStatus;
  version: number;
  details: ExpenseDetails;
  evidence: { title: string; version: string; section: string; excerpt: string; outcome: "standard" | "exception" };
  note: string | null;
  finance_note: string | null;
  updated_at: string;
};
export type ExpenseRecord = Expense & {
  timeline: { action: ExpenseAction | "submit"; actor: string; note: string | null; created_at: string; submitted_details?: ExpenseDetails | null; policy_evidence?: Expense["evidence"] | null }[];
};

export type ExpenseBacklogRow = {
  id: string;
  title: string;
  requester: string;
  stage: ExpenseStatus;
  responsible_role: string;
  stage_entered_at: string | null;
};

export type Attachment = { filename: string; url: string; size: number };

export type UsageRow = {
  calls: number;
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
  reasoning_tokens: number;
  total_tokens: number;
  cost_usd: number;
  cost_krw: number;
};
export type UsageReport = {
  model: string;
  pricing_usd_per_million: { input: number; output: number };
  krw_per_usd: number;
  totals: UsageRow;
  by_node: (UsageRow & { node: string })[];
  by_day: (UsageRow & { day: string })[];
};

// credentials: "include" on every call -- the backend sets an httpOnly
// session cookie (routes/auth.py) and every protected route reads it back;
// without this, cross-port fetches (frontend :3000, backend :8000) never
// attach the cookie and every request looks anonymous.
async function post<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => null);
    const message = detail?.detail;
    throw new Error(typeof message === "string" ? message : res.status === 422
      ? "Check the details you entered and try again."
      : `The request could not be completed (${res.status}).`);
  }
  return res.json();
}

export class ApiError extends Error {
  constructor(public readonly status: number, message: string) {
    super(message);
    this.name = "ApiError";
  }
}

async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, { credentials: "include", signal });
  if (!res.ok) {
    const detail = await res.json().catch(() => null);
    throw new ApiError(res.status, typeof detail?.detail === "string" ? detail.detail : `API error ${res.status} on ${path}`);
  }
  return res.json();
}

async function patch<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: "PATCH",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => null);
    throw new Error(detail?.detail || `API error ${res.status} on ${path}`);
  }
  return res.json();
}

async function del<T>(path: string): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, { method: "DELETE", credentials: "include" });
  if (!res.ok) {
    const detail = await res.json().catch(() => null);
    throw new Error(detail?.detail || `API error ${res.status} on ${path}`);
  }
  return res.json();
}

export const api = {
  getRunSocketTicket: () => post<{ ticket: string }>("/ws/runs/ticket", {}),
  listExpenses: () => get<Expense[]>("/expenses"),
  getExpense: (id: string) => get<ExpenseRecord>(`/expenses/${id}`),
  suggestExpense: (description: string) => post<Partial<ExpenseDetails>>("/expenses/suggest", { description }),
  createExpense: (id: string, details: ExpenseDetails) => post<ExpenseRecord>("/expenses", { id, details }),
  reviseExpense: (id: string, version: number, details: ExpenseDetails) =>
    post<ExpenseRecord>(`/expenses/${id}/commands`, { action: "submit", version, details }),
  decideExpense: (id: string, version: number, action: ExpenseAction, note?: string) =>
    post<ExpenseRecord>(`/expenses/${id}/commands`, { action, version, note: note || null }),
  // No role param -- self-service signup always creates a requester
  // (backend enforces this server-side regardless of what's sent).
  signup: (email: string, name: string, password: string) =>
    post<AuthUser>("/auth/signup", { email, name, password }),

  login: (email: string, password: string) => post<AuthUser>("/auth/login", { email, password }),

  logout: () => post<{ ok: boolean }>("/auth/logout", {}),

  me: (signal?: AbortSignal) => get<AuthUser>("/auth/me", signal),

  startRun: (message: string) => post<RunResponse>("/runs", { message }),

  sendMessage: (runId: string, message: string) =>
    post<RunResponse>(`/runs/${runId}/messages`, { message }),

  respondToApproval: (runId: string, approved: boolean, reason?: string) =>
    post<RunResponse>(`/runs/${runId}/approval`, { approved, reason: reason ?? null }),

  getRun: (runId: string) => get<any>(`/runs/${runId}`),

  listRuns: () => get<any[]>("/runs"),

  listNotifications: () => get<Notification[]>("/notifications"),

  getExpenseBacklog: () => get<ExpenseBacklogRow[]>("/admin/expense-backlog"),
  listUsers: () => get<AdminUser[]>("/admin/users"),

  createUser: (email: string, name: string, password: string, role: Role) =>
    post<AdminUser>("/admin/users", { email, name, password, role }),

  updateUser: (id: string, body: { name?: string; role?: Role }) =>
    patch<AdminUser>(`/admin/users/${id}`, body),

  deleteUser: (id: string) => del<{ deleted: boolean }>(`/admin/users/${id}`),

  getVisitorActivity: () => get<VisitorActivity>("/admin/visitor-activity"),
  getUsage: () => get<UsageReport>("/admin/usage"),

  listFeedback: () => get<AdminFeedback[]>("/admin/feedback"),

  replyToFeedback: (id: string, message: string) =>
    post<{ id: string; admin_reply: string; admin_reply_at: string }>(`/admin/feedback/${id}/reply`, { message }),

  // Dispatches a DOM event after marking read -- the rail badge
  // (Sidebar.tsx) and this page each fetch /notifications independently,
  // so without this the badge count only catches up on the next full
  // navigation/remount instead of the moment you actually read something.
  markNotificationRead: (id: string) =>
    post<{ id: string; read: boolean }>(`/notifications/${id}/read`, {}).then((r) => {
      window.dispatchEvent(new Event("notifications:changed"));
      return r;
    }),

  markAllNotificationsRead: () =>
    post<{ marked: number }>("/notifications/read-all", {}).then((r) => {
      window.dispatchEvent(new Event("notifications:changed"));
      return r;
    }),

  submitFeedback: (runId: string, rating: boolean, note?: string) =>
    post<{ run_id: string; rating: boolean }>(`/runs/${runId}/feedback`, { rating, note: note ?? null }),

  getFeedback: (runId: string) => get<{ rating: boolean | null }>(`/runs/${runId}/feedback`),

  listFolders: () => get<Folder[]>("/folders"),

  createFolder: (name: string) => post<Folder>("/folders", { name }),

  deleteFolder: (id: string) => del<{ deleted: boolean }>(`/folders/${id}`),

  setRunArchived: (runId: string, archived: boolean) =>
    patch<{ run_id: string; archived: boolean }>(`/runs/${runId}/archive`, { archived }),

  setRunFolder: (runId: string, folderId: string | null) =>
    patch<{ run_id: string; folder_id: string | null }>(`/runs/${runId}/folder`, { folder_id: folderId }),

  uploadAttachment: async (runId: string, file: File): Promise<Attachment> => {
    const body = new FormData();
    body.append("file", file);
    const res = await fetch(`${API_BASE}/runs/${runId}/attachments`, { method: "POST", credentials: "include", body });
    if (!res.ok) {
      const detail = await res.json().catch(() => null);
      throw new Error(detail?.detail || `API error ${res.status} on /runs/${runId}/attachments`);
    }
    return res.json();
  },
};

// Attachment URLs come back API-relative ("/uploads/...") -- this resolves
// them against the same API_BASE every other request uses, so they work
// whether the frontend and backend are on the same origin or not.
export function attachmentUrl(path: string): string {
  return `${API_BASE}${path}`;
}
