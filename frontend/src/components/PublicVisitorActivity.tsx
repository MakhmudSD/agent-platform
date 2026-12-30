"use client";

import { useEffect } from "react";
import { usePathname } from "next/navigation";
import { API_ORIGIN, USE_API_PROXY } from "@/lib/api";

const enabled = process.env.NEXT_PUBLIC_VISITOR_ACTIVITY === "true";
const API_BASE = USE_API_PROXY ? "/api/ax" : API_ORIGIN;
const sourceDomains = ["github.com", "linkedin.com", "hh.uz", "hh.ru", "mail.google.com", "google.com"];

// Map referrers into known, non-personal buckets *before* transmission.
// Arbitrary domains, URLs, search terms, credentials and user identifiers stay out.
function referralBucket(referrer: string): string {
  if (!referrer) return "direct-or-unknown";
  try {
    const source = new URL(referrer);
    if (source.username || source.password || !["http:", "https:"].includes(source.protocol)) return "other-site";
    if (source.origin === window.location.origin) return "internal";
    return sourceDomains.find(domain => source.hostname === domain || source.hostname.endsWith("." + domain)) || "other-site";
  } catch {
    return "other-site";
  }
}

// Stored only as a local yes/no exclusion (no identifier, page history, or
// referrer stored). Exclude a tab after it enters a private route, including
// logout, reload or browser Back. If storage is blocked, do not collect.
const exclusionKey = "ax-public-activity-excluded";
let excluded = false;
let lastPath: string | null = null;
let navigation = 0;
function exclude() {
  excluded = true;
  try { sessionStorage.setItem(exclusionKey, "yes"); } catch { /* already excluded */ }
}
function shouldExclude() {
  try { return excluded || sessionStorage.getItem(exclusionKey) === "yes"; }
  catch { return true; }
}
function isPrivatePath(path: string) {
  return path !== "/" && path !== "/demo" && path !== "/help" && path !== "/login";
}

export function VisitorActivityObserver() {
  const path = usePathname();
  useEffect(() => {
    if (!enabled || !path || path === lastPath) return;
    const previousPath = lastPath;
    lastPath = path;
    const turn = ++navigation;
    if (isPrivatePath(path)) { exclude(); return; }
    if (previousPath === null && document.referrer) {
      try {
        const previous = new URL(document.referrer);
        if (previous.origin === window.location.origin && isPrivatePath(previous.pathname)) exclude();
      } catch { /* ignored; arbitrary referrer never sent */ }
    }
    if ((path !== "/" && path !== "/demo") || shouldExclude()) return;
    const nav = navigator as Navigator & { globalPrivacyControl?: boolean };
    if (nav.doNotTrack === "1" || nav.globalPrivacyControl === true) return;
    const referral = previousPath !== null ? "internal" : referralBucket(document.referrer);
    // Existing auth boundary checks cookie presence, without identifying or
    // querying a user. Only this auth probe can include existing credentials.
    // A rejected/unavailable probe drops the event; no retry or model call.
    void (async () => {
      try {
        const eligibility = await fetch(API_BASE + "/auth/visitor-eligibility", {
          credentials: "include",
          referrerPolicy: "no-referrer",
          cache: "no-store",
          signal: AbortSignal.timeout(2500),
        });
        if (eligibility.status === 403) { exclude(); return; }
        if (eligibility.status !== 204 || turn !== navigation || shouldExclude()) return;
        await fetch(API_BASE + "/visitor-activity", {
          method: "POST",
          credentials: "omit",
          referrerPolicy: "no-referrer",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ page: path, referral }),
          keepalive: true,
        });
      } catch { /* optional analytics never blocks the public demo */ }
    })();
  }, [path]);
  return null;
}

export function PublicVisitorActivity() {
  const path = usePathname();
  if (!enabled || (path !== "/" && path !== "/demo")) return null;
  return <footer className="mx-auto max-w-4xl px-5 pb-6 text-xs text-text-secondary sm:px-8">
    Public page activity may be counted with minute-level time, page and broad referral source.
    These analytics collect no account identifiers, cookies, raw IP addresses or full referrer URLs and respect Do Not Track and Global Privacy Control.
    A separate sign-in check excludes sessions; slow or unavailable services and rate limits may cause events to be missed.
  </footer>;
}
