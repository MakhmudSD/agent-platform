import Link from "next/link";
import { Logo } from "@/components/Logo";

export function SessionStatus({ unavailable, redirecting, retry }: {
  unavailable: boolean;
  redirecting?: boolean;
  retry: () => void;
}) {
  return (
    <main className="grid min-h-screen place-items-center bg-app p-5 text-ink">
      <div className="w-full max-w-md rounded-xl border border-hairline bg-surface p-6">
        <Logo size={40} />
        <h1 className="mt-4 text-xl font-semibold">AX Platform</h1>
        {unavailable ? (
          <>
            <p role="alert" className="mt-2 text-sm text-text-secondary">
              Couldn’t connect to the workspace. Your session status is unknown. Try again in a moment.
            </p>
            <button type="button" onClick={retry} className="mt-4 rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-white">
              Try again
            </button>
          </>
        ) : (
          <p role="status" className="mt-2 text-sm text-text-secondary">
            {redirecting ? "Opening AX Platform…" : "Checking your session… Starting the workspace can take a minute."}
          </p>
        )}
        <p className="mt-4 text-sm text-text-secondary">
          <Link href="/demo" className="font-semibold text-accent-dark underline">Explore the shared workflow demo</Link> without signing in.
        </p>
      </div>
    </main>
  );
}
