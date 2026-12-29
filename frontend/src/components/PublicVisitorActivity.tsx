"use client";

import { useEffect, useRef } from "react";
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

export function PublicVisitorActivity() {
  const path = usePathname();
  const lastRecorded = useRef<string | null>(null);

  useEffect(() => {
    if (!enabled || (path !== "/" && path !== "/demo") || path === lastRecorded.current) return;
    const navigatorWithGpc = navigator as Navigator & { globalPrivacyControl?: boolean };
    if (navigator.doNotTrack === "1" || navigatorWithGpc.globalPrivacyControl === true) return;
    const referral = lastRecorded.current ? "internal" : referralBucket(document.referrer);
    lastRecorded.current = path;
    // Never use the normal API helper: this request has no session credentials.
    void fetch(API_BASE + "/visitor-activity", {
      method: "POST",
      credentials: "omit",
      referrerPolicy: "no-referrer",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ page: path, referral }),
      keepalive: true,
    }).catch(() => { /* optional telemetry never blocks the public demo */ });
  }, [path]);

  if (!enabled || (path !== "/" && path !== "/demo")) return null;
  return <footer className="mx-auto max-w-4xl px-5 pb-6 text-xs text-text-secondary sm:px-8">
    Public page activity may be counted with minute-level time, page and broad referral source.
    These analytics collect no account identifiers, cookies, raw IP addresses or full referrer URLs and respect Do Not Track and Global Privacy Control.
  </footer>;
}
