import assert from "node:assert/strict";
import { chromium } from "playwright";

const app = process.env.AX_VISITOR_TEST_APP || "http://127.0.0.1:3016";
const api = "http://localhost:8000";
const enabled = process.env.AX_TEST_VISITOR_ENABLED === "true";
const browser = await chromium.launch(process.env.AX_BROWSER_EXECUTABLE ? { executablePath: process.env.AX_BROWSER_EXECUTABLE, args: ["--disable-background-networking", "--disable-component-update", "--disable-sync", "--no-first-run", "--disable-default-apps"] } : {});
const fixture = { id: "synthetic", name: "Synthetic admin", email: "synthetic@example.test", role: "admin" };
const validEvent = { occurred_at: "2026-12-29T08:45:00Z", page: "/", referral: "github.com", country: null, network_prefix: null };

async function setup({ role = "admin", viewport = { width: 1280, height: 800 }, gpc = false, dnt = false, eligibility = 204, collection = 204 } = {}) {
  const page = await browser.newPage({ viewport, serviceWorkers: "block" });
  page.setDefaultTimeout(enabled ? 90_000 : 8000);
  if (gpc || dnt) await page.addInitScript(({ gpc, dnt }) => {
    if (gpc) Object.defineProperty(navigator, "globalPrivacyControl", { value: true });
    if (dnt) Object.defineProperty(navigator, "doNotTrack", { value: "1" });
  }, { gpc, dnt });
  const captured = [];
  let view = "error";
  let probes = 0, posts = 0;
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
    if (pathname === "/auth/visitor-eligibility" || pathname === "/visitor-activity") {
      const check = pathname === "/auth/visitor-eligibility";
      const responder = check ? eligibility : collection;
      const number = check ? ++probes : ++posts;
      const status = typeof responder === "function" ? await responder(number) : responder;
      try {
        if (status === "abort") return await route.abort();
        return await route.fulfill({ status, headers });
      } catch (error) {
        // A held synthetic response can be cancelled intentionally by the browser timeout.
        if (!page.isClosed() && !route.request().failure()) throw error;
      }
      return;
    }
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
  await page.getByRole("heading", { name: "AI prepares requests. People approve." }).waitFor();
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
  await page.getByRole("navigation").getByRole("link", { name: "Workflow guide", exact: true }).click();
  await page.waitForURL("**/help");
  await page.waitForTimeout(300);
  assert.equal(captured.length, enabled ? 2 : 0, "untracked pages don't collect events");
  await page.getByRole("link", { name: "Expense demo", exact: true }).click();
  await page.waitForURL("**/demo/expenses");
  await page.waitForTimeout(300);
  assert.equal(captured.length, enabled ? 2 : 0, "expense preview is not tracked");
  await page.close();

  if (enabled) {
    // Router remount: the second page must be internal, not the stale external referrer.
    const navigation = await setup();
    await navigation.page.goto(app + "/", { referer: "https://github.com/private?token=synthetic-secret" });
    await navigation.page.waitForFunction(() => performance.getEntriesByType("resource").filter(e => e.name.endsWith("/visitor-activity")).length === 1);
    await navigation.page.getByRole("link", { name: "AI workflow demo", exact: true }).click();
    await navigation.page.waitForURL("**/demo");
    await navigation.page.waitForFunction(() => performance.getEntriesByType("resource").filter(e => e.name.endsWith("/visitor-activity")).length === 2);
    assert.deepEqual(navigation.captured.filter(x => x.pathname === "/visitor-activity").map(x => JSON.parse(x.body)),
      [{ page: "/", referral: "github.com" }, { page: "/demo", referral: "internal" }]);
    await navigation.page.close();
    const entries = state => state.captured.filter(x => x.pathname === "/visitor-activity").map(x => JSON.parse(x.body));
    const waitProbe = (page, count = 1) => page.waitForFunction(count => performance.getEntriesByType("resource").filter(e => e.name.endsWith("/auth/visitor-eligibility")).length >= count, count);
    const waitPost = (page, count = 1) => page.waitForFunction(count => performance.getEntriesByType("resource").filter(e => e.name.endsWith("/visitor-activity")).length >= count, count);
    const github = "https://github.com/private?token=synthetic-secret";
    const toDemo = async page => {
      await page.getByRole("link", { name: "AI workflow demo", exact: true }).click();
      await page.waitForURL("**/demo");
    };
    // Cold auth probe: let it time out, then a genuine navigation may preserve
    // the initial broad category. No retransmission of the missed landing page.
    let releaseSlow;
    const slowResponse = new Promise(resolve => { releaseSlow = resolve; });
    const slow = await setup({ eligibility: n => n === 1 ? slowResponse : 204 });
    await slow.page.goto(app, { referer: github });
    await waitProbe(slow.page);
    assert.deepEqual(entries(slow), [], "unknown auth cannot collect");
    releaseSlow(204);
    await toDemo(slow.page);
    await waitPost(slow.page);
    assert.deepEqual(entries(slow), [{ page: "/demo", referral: "github.com" }], "cold-start navigation retains the initial source until a confirmed event");
    await slow.page.close();

    // Rapid navigation interrupts the first page before its auth check answers.
    let releaseRapid;
    const rapidResponse = new Promise(resolve => { releaseRapid = resolve; });
    const rapid = await setup({ eligibility: n => n === 1 ? rapidResponse : 204 });
    const rapidProbe = rapid.page.waitForRequest(request => request.url().endsWith("/auth/visitor-eligibility") && request.method() === "GET");
    await rapid.page.goto(app, { referer: github });
    await rapidProbe;
    await toDemo(rapid.page);
    releaseRapid(204);
    await waitPost(rapid.page);
    assert.deepEqual(entries(rapid), [{ page: "/demo", referral: "github.com" }], "stale landing probe must not erase or double-send the source");
    await rapid.page.close();

    // An explicit rejection isn't an acknowledgement. The next genuine route is
    // a different event, not a retry of the landing page, with the same source.
    for (const status of [429, 503]) {
      const rejected = await setup({ collection: n => n === 1 ? status : 204 });
      await rejected.page.goto(app, { referer: github });
      await waitPost(rejected.page);
      await toDemo(rejected.page);
      await waitPost(rejected.page, 2);
      assert.deepEqual(entries(rejected), [{ page: "/", referral: "github.com" }, { page: "/demo", referral: "github.com" }], "explicit rejected event retains source for a new page only");
      await rejected.page.close();
    }

    // Do not issue two POSTs with the same first source if the first one is
    // still in flight; this navigation may be missed rather than duplicated.
    let releasePost;
    const heldPost = new Promise(resolve => { releasePost = resolve; });
    const overlap = await setup({ collection: n => n === 1 ? heldPost : 204 });
    const firstPost = overlap.page.waitForRequest(request => request.url().endsWith("/visitor-activity") && request.method() === "POST");
    await overlap.page.goto(app, { referer: github });
    await firstPost;
    await toDemo(overlap.page);
    await overlap.page.getByRole("heading", { name: "AI prepares requests. People approve." }).waitFor();
    await overlap.page.waitForTimeout(250);
    releasePost(204);
    await waitPost(overlap.page);
    await overlap.page.waitForTimeout(300);
    assert.deepEqual(entries(overlap), [{ page: "/", referral: "github.com" }], "overlapping navigation cannot duplicate initial referral");
    await overlap.page.getByRole("navigation").getByRole("link", { name: "Workflow guide", exact: true }).click();
    await overlap.page.waitForURL("**/help");
    await toDemo(overlap.page);
    await waitPost(overlap.page, 2);
    assert.deepEqual(entries(overlap), [{ page: "/", referral: "github.com" }, { page: "/demo", referral: "internal" }]);
    await overlap.page.close();

    // Without a response the server may have recorded the event. Do not retry
    // or duplicate the original external attribution on a new route.
    const uncertain = await setup({ collection: n => n === 1 ? "abort" : 204 });
    await uncertain.page.goto(app, { referer: github });
    await waitPost(uncertain.page);
    await toDemo(uncertain.page);
    await waitPost(uncertain.page, 2);
    assert.deepEqual(entries(uncertain), [{ page: "/", referral: "github.com" }, { page: "/demo", referral: "internal" }]);
    await uncertain.page.close();

    // A still-running older auth check can prove a signed-in tab. New routes
    // must not overtake that proof (even if their own probe would allow it).
    let releaseDenied;
    const deniedResponse = new Promise(resolve => { releaseDenied = resolve; });
    const lateDenied = await setup({ eligibility: n => n === 1 ? deniedResponse : 204 });
    const deniedProbe = lateDenied.page.waitForRequest(request => request.url().endsWith("/auth/visitor-eligibility") && request.method() === "GET");
    await lateDenied.page.goto(app, { referer: github });
    await deniedProbe;
    await toDemo(lateDenied.page);
    releaseDenied(403);
    await waitProbe(lateDenied.page);
    await lateDenied.page.waitForTimeout(350);
    assert.deepEqual(entries(lateDenied), [], "known signed-in tab must not collect");
    await lateDenied.page.close();

    // GPC changed while an async probe is pending must be honored and sticky.
    let releaseOptOut;
    const optOutResponse = new Promise(resolve => { releaseOptOut = resolve; });
    const lateOptOut = await setup({ eligibility: () => optOutResponse });
    const optOutProbe = lateOptOut.page.waitForRequest(request => request.url().endsWith("/auth/visitor-eligibility") && request.method() === "GET");
    await lateOptOut.page.goto(app, { referer: github });
    await optOutProbe;
    await lateOptOut.page.evaluate(() => Object.defineProperty(navigator, "globalPrivacyControl", { value: true, configurable: true }));
    releaseOptOut(204);
    await waitProbe(lateOptOut.page);
    await lateOptOut.page.waitForTimeout(250);
    await lateOptOut.page.evaluate(() => Object.defineProperty(navigator, "globalPrivacyControl", { value: false, configurable: true }));
    await toDemo(lateOptOut.page);
    await lateOptOut.page.waitForTimeout(350);
    assert.deepEqual(entries(lateOptOut), [], "opt-out clears source and stays excluded");
    assert.equal(lateOptOut.captured.length, 1);
    await lateOptOut.page.close();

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
      await optedOut.page.getByRole("heading", { name: "Automate internal work. Keep people in control." }).waitFor();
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
