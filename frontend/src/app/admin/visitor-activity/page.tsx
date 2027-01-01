"use client";

import { useEffect, useState } from "react";
import { api, type VisitorActivity } from "@/lib/api";

const labels: Record<string, string> = {
  "direct-or-unknown": "Direct / unknown",
  internal: "Internal navigation",
  "other-site": "Other site",
};
export default function VisitorActivityPage() {
  const [report, setReport] = useState<VisitorActivity | null>(null);
  const [failed, setFailed] = useState(false);
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    let active = true;
    api.getVisitorActivity().then(data => { if (active) setReport(data); })
      .catch(() => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [refresh]);
  const pending = report === null && !failed;

  function reload() {
    setFailed(false);
    setReport(null);
    setRefresh(value => value + 1);
  }

  return (
    <div className="p-5 sm:p-8">
      <h1 className="text-2xl font-semibold">Visitor activity</h1>
      <p className="mt-2 max-w-2xl text-sm text-text-secondary">
        Public landing and sample walkthrough page events only. These are not unique people or verified recruiter visits; automated, repeated or internal test traffic may be included. Referral shows an unverified broad source, not a visitor’s identity or purpose.
      </p>
      <p className="mt-2 max-w-2xl text-sm text-text-secondary">
        Country and network prefix are unavailable until a trusted provider signal is verified. No raw IPs or account identifiers are collected by this feature.
      </p>
      <button type="button" disabled={pending} onClick={reload} className="my-4 rounded-md border border-hairline px-3 py-2 text-sm font-semibold disabled:opacity-60">
        {failed ? "Try again" : "Refresh activity"}
      </button>
      {pending && <p role="status" className="text-sm text-text-secondary">Loading visitor activity…</p>}
      {failed && <p role="alert" className="text-sm text-warning-strong">Couldn’t load visitor activity.</p>}
      {report && !report.enabled && <p role="status" className="rounded-xl border border-hairline bg-surface p-4 text-sm">Collection is disabled. Historical visits cannot be reconstructed.</p>}
      {report?.enabled && (
        <>
          <div className="mb-4 rounded-xl border border-hairline bg-surface p-4">
            <p className="text-sm text-text-secondary">Recent recorded page events</p>
            <p className="mt-1 text-2xl font-semibold">{report.events.length}{report.events.length >= report.limit ? "+" : ""}</p>
            <p className="mt-1 text-xs text-text-secondary">Latest {report.limit}, within {report.retention_days} days. Rate-limited collection; not a complete traffic count.</p>
          </div>
          <p className="mb-4 text-sm text-text-secondary">Recorded today (UTC): {report.daily_count} / {report.daily_limit}.</p>
          {report.daily_count >= report.daily_limit && <p role="status" className="mb-4 text-sm text-warning-strong">Daily recording limit reached. Additional events are not recorded until the next UTC day.</p>}
          {report.events.length === 0 && <p role="status" className="text-sm text-text-secondary">No recorded page events in this window.</p>}
          {report.events.length > 0 && (
            <div className="overflow-x-auto rounded-xl border border-hairline">
              <table className="w-full whitespace-nowrap text-left text-sm">
                <caption className="sr-only">Recent public page events</caption>
                <thead className="border-b border-hairline"><tr>
                  {["Time (UTC)", "Public page", "Referral source", "Country", "Network prefix"].map(label => <th key={label} scope="col" className="px-3 py-2 font-semibold">{label}</th>)}
                </tr></thead>
                <tbody className="divide-y divide-hairline">{report.events.map((event, index) => (
                  <tr key={index}>
                    <td className="px-3 py-2"><time dateTime={event.occurred_at}>{new Date(event.occurred_at).toISOString().slice(0, 16).replace("T", " ")}</time></td>
                    <td className="px-3 py-2">{event.page === "/" ? "Landing page" : "Sample walkthrough"}</td>
                    <td className="px-3 py-2">{labels[event.referral] ?? event.referral}</td>
                    <td className="px-3 py-2">Unknown</td>
                    <td className="px-3 py-2">Unknown</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  );
}
