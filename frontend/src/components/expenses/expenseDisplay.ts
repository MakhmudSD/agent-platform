import type { ExpenseStatus } from "@/lib/api";

export const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

export const statusLabels: Record<ExpenseStatus, string> = {
  budget_owner: "Waiting for budget owner",
  finance: "Waiting for Finance",
  changes_requested: "Changes requested",
  approved: "Approved",
  declined: "Declined",
};
