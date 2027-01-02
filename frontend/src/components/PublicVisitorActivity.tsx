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
// One broad category, held only in this document/SPA lifetime until an event
// acknowledges it. Never retain the underlying referrer or a visitor ID.
let pendingReferral: string | null = null;
let eligibilityInFlight: Promise<boolean> | null = null;
let posting = false;
function exclude() {
  excluded = true;
  pendingReferral = null;
  try { sessionStorage.setItem(exclusionKey, "yes"); } catch { /* already excluded */ }
}
function shouldExclude() {
  try { return excluded || sessionStorage.getItem(exclusionKey) === "yes"; }
  catch { return true; }
}
function isPrivatePath(path: string) {
  return path !== "/" && path !== "/demo" && path !== "/demo/expenses" && path !== "/help" && path !== "/login";
}

function canCollect() {
  const nav = navigator as Navigator & { globalPrivacyControl?: boolean };
  if (shouldExclude() || nav.doNotTrack === "1" || nav.globalPrivacyControl === true) {
    exclude();
    return false;
  }
  return true;
}

// Existing auth boundary checks cookie presence, without identifying or
// querying a user. A rejected/unavailable probe suppresses this event.
async function probeEligibility(): Promise<boolean> {
  try {
    const eligibility = await fetch(API_BASE + "/auth/visitor-eligibility", {
      credentials: "include",
      referrerPolicy: "no-referrer",
      cache: "no-store",
      signal: AbortSignal.timeout(2500),
    });
    if (eligibility.status === 403) exclude();
    return eligibility.status === 204;
  } catch { return false; }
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
    if (!canCollect() || (path !== "/" && path !== "/demo")) return;
    if (previousPath === null) pendingReferral = referralBucket(document.referrer);
    const current = () => turn === navigation && window.location.pathname === path && canCollect();
    void (async () => {
      // A quick navigation may supersede a pending check. Let that bounded
      // check finish before making this route's own fresh check: a 403 must
      // remain sticky and an earlier 204 cannot authorize a later route.
      const preceding = eligibilityInFlight;
      if (preceding) await preceding;
      if (!current() || posting) return;
      const probe = probeEligibility();
      eligibilityInFlight = probe;
      const eligible = await probe;
      if (eligibilityInFlight === probe) eligibilityInFlight = null;
      if (!eligible || !current() || posting) return;

      // Do not replay a missed page or concurrently reuse its source. Only a
      // new genuine eligible navigation can make a new observation.
      posting = true;
      try {
        const result = await fetch(API_BASE + "/visitor-activity", {
          method: "POST",
          credentials: "omit",
          referrerPolicy: "no-referrer",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ page: path, referral: pendingReferral ?? "internal" }),
          keepalive: true,
          signal: AbortSignal.timeout(2500),
        });
        // The recorder's explicit rejections indicate no accepted event.
        // Any acknowledgement or ambiguous status consumes the category;
        // never attribute it twice when delivery cannot be determined.
        if (![400, 403, 413, 415, 429, 503].includes(result.status)) pendingReferral = null;
      } catch {
        // A lost response can hide a recorded POST; do not reattribute it.
        pendingReferral = null;
      } finally { posting = false; }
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
    A separate sign-in check excludes sessions. First visits to sleeping servers, slow or unavailable services and rate limits may be missed; only a later public-page observation may carry the original broad source, never a replay of the missed page.
  </footer>;
}
