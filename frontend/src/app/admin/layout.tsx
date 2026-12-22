"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { AdminNav } from "@/components/AdminNav";
import { SessionStatus } from "@/components/SessionStatus";
import { AuthProvider, useAuth } from "@/lib/auth";

function AdminWorkspace({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const { user, status, retrySession } = useAuth();

  useEffect(() => {
    if (status === "signed-out") router.replace("/login");
    else if (user && user.role !== "admin") router.replace("/workspace");
  }, [status, user, router]);

  if (!user || user.role !== "admin") {
    return <SessionStatus unavailable={status === "unavailable"} redirecting={status === "signed-out" || Boolean(user)} retry={retrySession} />;
  }

  return (
    <div className="flex min-h-screen bg-app">
      <AdminNav />
      <main className="flex-1 min-w-0">{children}</main>
    </div>
  );
}

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  return <AuthProvider><AdminWorkspace>{children}</AdminWorkspace></AuthProvider>;
}
