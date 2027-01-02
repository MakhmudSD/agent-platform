import Link from "next/link";
import { Logo } from "@/components/Logo";
import { PublicVisitorActivity } from "@/components/PublicVisitorActivity";

export function PublicPage({ children, wide = false }: { children: React.ReactNode; wide?: boolean }) {
  return (
    <div className="min-h-screen bg-app text-ink">
      <header className="border-b border-hairline bg-surface">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-5 py-4 sm:px-8">
          <Link href="/" className="inline-flex items-center gap-2 font-semibold"><Logo /> AX Platform</Link>
          <nav aria-label="Public navigation" className="flex flex-wrap gap-4 text-sm font-medium">
            <Link className="hover:underline" href="/demo">AI workflow demo</Link>
            <Link className="hover:underline" href="/demo/expenses">Expense demo</Link>
            <Link className="hover:underline" href="/help">Workflow guide</Link>
            <Link className="hover:underline" href="/login">Sign in</Link>
          </nav>
        </div>
      </header>
      <main className={`mx-auto ${wide ? "max-w-6xl" : "max-w-4xl"} px-5 py-8 sm:px-8 sm:py-12`}>{children}</main>
      <PublicVisitorActivity />

    </div>
  );
}
