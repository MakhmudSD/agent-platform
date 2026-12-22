export const dynamic = "force-static";

export function GET() {
  // Captured at build time, not inferred from main or a runtime browser call.
  const sha = process.env.VERCEL_GIT_COMMIT_SHA ?? process.env.AX_RELEASE_SHA ?? "";
  return Response.json({ component: "frontend", revision: /^[0-9a-f]{40}$/i.test(sha) ? sha.toLowerCase() : null });
}
