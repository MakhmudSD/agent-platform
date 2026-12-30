import assert from "node:assert/strict";
import { chromium } from "playwright";

const app = process.env.AX_VISITOR_TEST_APP || "http://127.0.0.1:3016";
const api = "http://localhost:8000";
const enabled = process.env.AX_TEST_VISITOR_ENABLED === "true";
const browser = await chromium.launch();
const fixture = { id: "synthetic", name: "Synthetic admin", email: "synthetic@example.test", role: "admin" };
const validEvent = { occurred_at: "2026-12-29T08:45:00Z", page: "/", referral: "github.com", country: null, network_prefix: null };

async function setup({ role = "admin", viewport = { width: 1280, height: 800 }, gpc = false, dnt = false, eligibility = 204 } = {}) {
  const page = await browser.newPage({ viewport, serviceWorkers: "block" });
  page.setDefaultTimeout(enabled ? 90_000 : 8000);
  if (gpc || dnt) await page.addInitScript(({ gpc, dnt }) => {
    if (gpc) Object.defineProperty(navigator, "globalPrivacyControl", { value: true });
    if (dnt) Object.defineProperty(navigator, "doNotTrack", { value: "1" });
  }, { gpc, dnt });
  const captured = [];
  let view = "error";
  await page.route("**/*", async route => {
    const { origin, pathname } = new URL(route.request().url());
    if (origin === app) return route.continue();
    if (origin !== api) return route.abort();
    const method = route.request().method();
    const headers = {
      "Access-Control-Allow-Origin": app,
      "Access-Control-Allow-Credentials": "true",
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type",
    };
    if (method === "OPTIONS") return route.fulfill({ status: 204, headers });
    const requestHeaders = await route.request().allHeaders();
    captured.push({ pathname, method, requestHeaders, body: route.request().postData() });
    const answer = (status, json) => route.fulfill({ status, headers, json });
    if (pathname === "/auth/visitor-eligibility") return route.fulfill({ status: eligibility, headers });
    if (pathname === "/visitor-activity") return route.fulfill({ status: 204, headers });
    if (pathname === "/auth/me") return role === "signed-out"
      ? answer(401, { detail: "Not authenticated" }) : answer(200, { ...fixture, role });
    if (pathname === "/admin/usage") return answer(503, { detail: "synthetic usage outage" });
    if (pathname === "/admin/visitor-activity") {
      if (view === "error") return answer(503, { detail: "synthetic outage" });
      return answer(200, {
        enabled: view !== "disabled", retention_days: 14, limit: 100,
        daily_count: view === "full" ? 500 : view === "event" ? 1 : 0, daily_limit: 500,
        events: view === "event" || view === "full" ? [validEvent] : [],
      });
    }
    return answer(200, []);
  });
  return { page, captured, setView: value => { view = value; } };
}

try {
  const { page, captured } = await setup();
  await page.goto(app + "/demo?ignored=synthetic-secret", { referer: "https://github.com/private?token=synthetic-secret" });
  await page.getByRole("heading", { name: "One cent changes the approval route" }).waitFor();
  if (enabled) {
    await page.getByText(/Public page activity may be counted/).waitFor();
    await page.waitForFunction(() => performance.getEntriesByType("resource").some(e => e.name.endsWith("/visitor-activity")));
    assert.equal(captured.length, 2);
    assert.equal(captured[0].pathname, "/auth/visitor-eligibility");
    assert.deepEqual(JSON.parse(captured[1].body), { page: "/demo", referral: "github.com" });
    assert.equal(captured[1].requestHeaders.cookie, undefined);
    assert.equal(captured[1].requestHeaders.referer, undefined);
    assert.equal(captured[1].pathname, "/visitor-activity");
  } else {
    await page.waitForTimeout(500);
    assert.deepEqual(captured, [], "public walkthrough remains API-free with tracking off");
  }
  await page.getByRole("link", { name: "Workflow guide", exact: true }).click();
  await page.waitForURL("**/help");
  await page.waitForTimeout(300);
  assert.equal(captured.length, enabled ? 2 : 0, "untracked pages don't collect events");
  await page.close();

  if (enabled) {
    // Router remount: the second page must be internal, not the stale external referrer.
    const navigation = await setup();
    await navigation.page.goto(app + "/", { referer: "https://github.com/private?token=synthetic-secret" });
    await navigation.page.waitForFunction(() => performance.getEntriesByType("resource").filter(e => e.name.endsWith("/visitor-activity")).length === 1);
    await navigation.page.getByRole("link", { name: "Sample walkthrough", exact: true }).click();
    await navigation.page.waitForURL("**/demo");
    await navigation.page.waitForFunction(() => performance.getEntriesByType("resource").filter(e => e.name.endsWith("/visitor-activity")).length === 2);
    assert.deepEqual(navigation.captured.filter(x => x.pathname === "/visitor-activity").map(x => JSON.parse(x.body)),
      [{ page: "/", referral: "github.com" }, { page: "/demo", referral: "internal" }]);
    await navigation.page.close();
    for (const status of [403, 503]) {
      const signed = await setup({ eligibility: status });
      await signed.page.goto(app);
      await signed.page.waitForFunction(() => performance.getEntriesByType("resource").some(e => e.name.endsWith("/auth/visitor-eligibility")));
      assert.equal(signed.captured.some(x => x.pathname === "/visitor-activity"), false);
      if (status === 403) {
        await signed.page.reload();
        await signed.page.waitForTimeout(500);
        assert.equal(signed.captured.length, 1, "sticky exclusion survives signout/reload");
      }
      await signed.page.close();
    }
    for (const setting of [{ gpc:true }, { dnt:true }]) {
      const optedOut = await setup(setting);
      await optedOut.page.goto(app);
      await optedOut.page.getByRole("heading", { name: "Expense approvals, from request to decision" }).waitFor();
      await optedOut.page.waitForTimeout(350);
      assert.deepEqual(optedOut.captured, []);
      await optedOut.page.close();
    }
  }

  for (const viewport of [{ width: 1280, height: 800 }, { width: 390, height: 844 }]) {
    const admin = await setup({viewport});
    await admin.page.goto(app + "/admin");
    const tab = admin.page.getByRole("link", { name: "Visitor activity" });
    await tab.click();
    await admin.page.getByRole("heading", { name: "Visitor activity" }).waitFor();
    await admin.page.getByRole("alert").filter({ hasText: /Couldn’t load visitor activity/ }).waitFor();
    admin.setView("disabled");
    await admin.page.getByRole("button", { name: "Try again" }).click();
    await admin.page.getByText(/Collection is disabled/).waitFor();
    admin.setView("empty");
    await admin.page.getByRole("button", { name: "Refresh activity" }).click();
    await admin.page.getByText(/No recorded page events/).waitFor();
    admin.setView("event");
    await admin.page.getByRole("button", { name: "Refresh activity" }).click();
    await admin.page.getByRole("table", { name: "Recent public page events" }).waitFor();
    await admin.page.getByRole("cell", { name: "Landing page" }).waitFor();
    await admin.page.getByRole("cell", { name: "github.com" }).waitFor();
    await admin.page.getByRole("cell", { name: "Unknown" }).first().waitFor();
    assert.equal(await admin.page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    admin.setView("full");
    await admin.page.getByRole("button", { name: "Refresh activity" }).click();
    await admin.page.getByText(/Daily recording limit reached/).waitFor();
    await admin.page.goto(app + "/");
    await admin.page.waitForTimeout(500);
    assert.equal(admin.captured.filter(x => x.pathname === "/visitor-activity").length, 0);
    await admin.page.close();
  }
  for (const role of ["signed-out", "requester"]) {
    const denied = await setup({ role });
    await denied.page.goto(app + "/admin/visitor-activity");
    await denied.page.waitForURL(role === "signed-out" ? "**/login" : "**/workspace");
    assert.equal(denied.captured.some(x => x.pathname === "/admin/visitor-activity"), false);
    await denied.page.close();
  }
  console.log("PASS visitor activity admin error/disabled/empty/data, desktop/mobile, nonadmin/signed-out; public API behavior and privacy controls ("+ (enabled ? "ON" : "OFF") +")");
} finally {
  await browser.close();
}
