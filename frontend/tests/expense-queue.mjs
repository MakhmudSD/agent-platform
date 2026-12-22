import assert from "node:assert/strict";
import { chromium } from "playwright";

const app = "http://127.0.0.1:3000";
const api = "http://localhost:8000";
const user = { id: "fixture", email: "approver@example.test", name: "Demo Approver", role: "approver" };
const expense = {
  id: "fixture-expense",
  status: "budget_owner",
  details: { title: "Synthetic conference request", amount: "150" },
  requester: "Example employee",
};
const response = (status, json) => ({
  status,
  json,
  headers: {
    "Access-Control-Allow-Origin": app,
    "Access-Control-Allow-Credentials": "true",
  },
});

async function waitForServer() {
  for (let i = 0; i < 30; i++) {
    try {
      if ((await fetch(app, { signal: AbortSignal.timeout(1000) })).ok) return;
    } catch {
      // The local production server may still be starting.
    }
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  throw new Error("Local AX frontend did not start");
}

await waitForServer();
const browser = await chromium.launch();
try {
  const page = await browser.newPage({ serviceWorkers: "block" });
  page.setDefaultTimeout(5000);
  const requests = [];
  await page.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (url.origin === app) return route.continue();
    if (url.origin !== api) return route.abort();
    if (url.pathname === "/auth/me") return route.fulfill(response(200, user));
    if (url.pathname === "/expenses") {
      const next = requests.shift();
      return next ? next(route) : route.fulfill(response(200, []));
    }
    return route.fulfill(response(200, []));
  });
  const queue = page.getByRole("region", { name: "Needs my decision" });
  const clear = queue.getByText("Your queue is clear.", { exact: true });
  const alert = queue.getByRole("alert");
  const item = queue.getByText(expense.details.title, { exact: true });
  const refresh = queue.getByRole("button", { name: "Refresh requests" });
  const focus = () => page.evaluate(() => window.dispatchEvent(new Event("focus")));

  // A successful empty result and a failed refresh are mutually exclusive.
  await page.goto(app + "/workspace", { waitUntil: "domcontentloaded" });
  await clear.waitFor();
  requests.push((route) => route.fulfill(response(503, { detail: "fixture" })));
  await refresh.click();
  await alert.waitFor();
  assert.equal(await clear.count(), 0, "an outage must not look like a clear queue");

  // A retry replaces the error with current results.
  requests.push((route) => route.fulfill(response(200, [expense])));
  await refresh.click();
  await item.waitFor();
  assert.equal(await alert.count(), 0);

  // An older focus response cannot overwrite the result of a newer one.
  let oldRequest;
  const oldArrived = new Promise((resolve) => {
    requests.push((route) => { oldRequest = route; resolve(); });
  });
  await focus();
  await Promise.race([oldArrived, new Promise((_, reject) => {
    const timer = setTimeout(() => reject(new Error("No focus refresh")), 5000);
    oldArrived.then(() => clearTimeout(timer));
  })]);
  requests.push((route) => route.fulfill(response(200, [])));
  await focus();
  await clear.waitFor();
  await oldRequest.fulfill(response(200, [expense]));
  // Give Chromium a chance to process the old response before inspecting the UI.
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  assert.equal(await item.count(), 0, "an older response must not restore outdated requests");
  assert.equal(await clear.count(), 1);
  console.log("PASS: AX expense queue outage, recovery, and out-of-order refresh");
} finally {
  await browser.close();
}
