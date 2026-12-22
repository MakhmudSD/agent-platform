"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { SessionStatus } from "@/components/SessionStatus";
import { Sidebar } from "@/components/Sidebar";
import { AuthProvider, useAuth } from "@/lib/auth";

function WorkspaceLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const { status, user, retrySession } = useAuth();

  useEffect(() => {
    if (status === "signed-out") {
      const next = location.pathname === "/workspace" && location.search
        ? "?next=" + encodeURIComponent("/workspace" + location.search) : "";
      router.replace("/login" + next);
    }
    else if (user?.role === "admin") router.replace("/admin");
  }, [router, status, user?.role]);

  if (!user || user.role === "admin") {
    return <SessionStatus unavailable={status === "unavailable"} redirecting={status === "signed-out" || user?.role === "admin"} retry={retrySession} />;
  }

  return (
    <div className="flex min-h-screen">
      <Sidebar />
      {children}
    </div>
  );
}

// Keep one authenticated Sidebar between workspace routes, but never mount
// its private lists or notifications while the session is still unknown.
export default function AppLayout({ children }: { children: React.ReactNode }) {
  return <AuthProvider><WorkspaceLayout>{children}</WorkspaceLayout></AuthProvider>;
}
