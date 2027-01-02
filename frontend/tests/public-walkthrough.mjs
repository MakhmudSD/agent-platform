import assert from "node:assert/strict";
import { chromium } from "playwright";

const app = process.env.AX_TEST_APP_URL ?? "http://127.0.0.1:3000";
const api = "http://localhost:8000";
const browser = await chromium.launch(process.env.AX_BROWSER_EXECUTABLE ? { executablePath: process.env.AX_BROWSER_EXECUTABLE, args: ["--disable-background-networking", "--disable-component-update", "--disable-sync", "--no-first-run", "--disable-default-apps"] } : {});
const user = { id: "review-fixture", email: "reviewer@example.test", name: "Fixture Employee", role: "requester" };

async function fixture(viewport) {
  const page = await browser.newPage({ viewport, serviceWorkers: "block" });
  page.setDefaultTimeout(6000);
  const calls = [];
  const sessions = [];
  let backlogAttempts = 0;
  let releaseBacklog = () => {};
  const secondBacklog = new Promise((resolve) => { releaseBacklog = resolve; });
  let revision = false;
  const submittedDetails = { title: "Replay revision", kind: "training", amount: "3000.00", event_date: "2027-02-12", cost_center: "ENG", justification: "Synthetic course cost." };
  const oldEvidence = { title: "Fixture policy", version: "1.0", section: "2.1", excerpt: "Standard review.", outcome: "standard" };
  const newEvidence = { ...oldEvidence, section: "2.2", excerpt: "Finance review.", outcome: "exception" };
  const asked = { action: "request_changes", actor: "Budget Owner", note: "Add the mandatory course materials cost.", created_at: "2026-12-22T00:00:00Z" };
  const initial = { action: "submit", actor: "Employee", note: null, created_at: "2026-12-22T00:00:00Z", submitted_details: submittedDetails, policy_evidence: oldEvidence };
  await page.route("**/*", (route) => {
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
    calls.push({ method, pathname });
    const answer = (status, json) => route.fulfill({ status, json, headers });
    if (pathname === "/auth/me") {
      const session = sessions.shift();
      return session ? session(answer, route) : answer(401, { detail: "Not authenticated" });
    }
    if (pathname === "/auth/login") return answer(200, user);
    if (pathname === "/expenses/revision-fixture/commands") {
      const body = route.request().postDataJSON();
      assert.equal(body.action, "submit");
      assert.equal(body.version, 2);
      assert.equal(body.details.amount, "3000.01");
      revision = true;
    }
    if (pathname === "/expenses/revision-fixture" || revision && pathname === "/expenses/revision-fixture/commands") {
      const details = revision ? { ...submittedDetails, amount: "3000.01" } : submittedDetails;
      return answer(200, {
        id: "revision-fixture", requester: "Fixture Employee", version: revision ? 3 : 2,
        status: revision ? "finance" : "changes_requested", note: revision ? null : asked.note,
        details, evidence: revision ? newEvidence : oldEvidence,
        timeline: revision ? [initial, asked, { ...initial, submitted_details: details, policy_evidence: newEvidence }] : [initial, asked],
      });
    }
    if (pathname.startsWith("/expenses/")) return answer(404, { detail: "Synthetic expense missing" });
    if (pathname === "/admin/expense-backlog") {
      backlogAttempts += 1;
      if (backlogAttempts === 1) return answer(503, { detail: "Synthetic backlog outage" });
      if (backlogAttempts === 3) return answer(200, Array.from({ length: 100 }, (_, index) => ({
        id: `pending-fixture-${index}`, title: `Pending expense ${index + 1}`, requester: "Fixture Employee",
        stage: "budget_owner", responsible_role: "Budget Owner",
        stage_entered_at: new Date(Date.now() - (100 - index) * 3600 * 1000).toISOString(),
      })));
      return secondBacklog.then(() => answer(200, [{
        id: "pending-fixture", title: "Synthetic training revision", requester: "Fixture Employee",
        stage: "changes_requested", responsible_role: "Employee",
        stage_entered_at: new Date(Date.now() - 25 * 3600 * 1000).toISOString(),
      }, {
        id: "legacy-fixture", title: "Unverified legacy stage", requester: "Fixture Employee",
        stage: "budget_owner", responsible_role: "Budget Owner", stage_entered_at: null,
      }]));
    }
    if (pathname === "/admin/usage") return answer(503, { detail: "No synthetic usage report" });
    return answer(200, []);
  });
  return { page, calls, sessions, releaseBacklog };
}

try {
  const release = await fetch(app + "/release.json");
  assert.equal(release.status, 200);
  assert.deepEqual(await release.json(), {
    component: "frontend",
    revision: process.env.AX_RELEASE_SHA?.toLowerCase() ?? null,
  });
  for (const viewport of [{ width: 1366, height: 768 }, { width: 390, height: 844 }]) {
    const { page, calls } = await fixture(viewport);
    await page.goto(app);
    // A real 401 takes the visitor to Login, not to the outage screen.
    await page.getByRole("heading", { name: "Automate internal work. Keep people in control." }).waitFor();
    await page.getByRole("link", { name: "Sign in", exact: true }).click();
    await page.waitForURL("**/login");
    await page.getByRole("link", { name: "Explore shared workflow demo" }).click();
    await page.getByRole("heading", { name: "AI prepares requests. People approve." }).waitFor();
    await page.getByText("Missing date", {exact:true}).waitFor();
    assert.equal(await page.getByRole("button",{name:"Replay test approval →"}).count(),0);
    await page.getByRole("button",{name:"Send saved reply →"}).click();
    await page.getByRole("article",{name:"Recorded tool action"}).waitFor();
    await page.getByText("Awaiting approval",{exact:true}).waitFor();
    await page.getByText("Needed on 2027-03-17.",{exact:true}).waitFor();
    await page.getByText("Preview other roles",{exact:true}).click();
    await page.getByRole("button",{name:"Admin",exact:true}).click();
    assert.equal(await page.getByRole("button",{name:"Replay test approval →"}).count(),0);
    await page.getByRole("button",{name:"Finance",exact:true}).click();
    await page.getByText("Not visible to this role",{exact:true}).waitFor();
    assert.equal(await page.getByRole("button",{name:"Replay test approval →"}).count(),0);
    await page.getByRole("button",{name:"Employee",exact:true}).click();
    assert.equal(await page.getByRole("button",{name:"Replay test approval →"}).count(),0);
    await page.getByRole("button",{name:"Open Budget Owner view →"}).click();
    assert.equal(await page.getByRole("button",{name:"Budget Owner",exact:true}).getAttribute("aria-pressed"),"true");
    assert.equal(await page.getByText("Approved · workflow finalized",{exact:true}).count(),0);
    await page.getByRole("button",{name:"Replay test approval →"}).click();
    await page.getByText("Approved · workflow finalized",{exact:true}).waitFor();
    await page.getByText("Employee view",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Restart demo"}).click();
    await page.getByRole("button",{name:"Budget Owner",exact:true}).click();
    await page.getByText("Not visible to this role",{exact:true}).waitFor();
    assert.equal(await page.getByRole("button",{name:"Replay test approval →"}).count(),0);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await page.getByRole("link", {name:"See the recorded expense walkthrough"}).click();
    await page.getByRole("heading", { name: "One cent changes the approval route" }).waitFor();
    const standard = page.getByRole("article", { name: "Platform Engineering Conference" });
    const exception = page.getByRole("article", { name: "Distributed Systems Training" });
    await standard.getByText("$3,000.00", { exact: true }).waitFor();
    await exception.getByText("$3,000.01", { exact: true }).waitFor();
    await standard.getByText(/Section 2\.1 · v1\.0/).waitFor();
    await exception.getByText(/Section 2\.2 · v1\.0/).waitFor();
    await standard.getByText("View recorded decision history").click();
    await standard.getByText("Budget Owner: Approved", { exact: true }).waitFor();
    await exception.getByText("View recorded decision history").click();
    await exception.getByText("Finance: Sent to the Budget Owner", { exact: true }).waitFor();
    await exception.getByText(/API returned 404/).waitFor();
    await exception.getByText("Budget Owner: Declined", { exact: true }).waitFor();
    const recordedRevision = page.getByRole("article", { name: "Synthetic revised request" });
    await recordedRevision.getByText("View recorded decision history").click();
    await recordedRevision.getByText("Budget Owner: Returned for changes", { exact: true }).waitFor();
    await recordedRevision.getByText("Employee: Sent to Finance", { exact: true }).waitFor();
    await recordedRevision.getByText("$3,000.01 · Policy section 2.2", { exact: true }).waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await page.getByRole("navigation").getByRole("link", { name: "Workflow guide", exact: true }).click();
    await page.getByRole("heading", { name: "How a shared AI workflow works" }).waitFor();
    await page.getByRole("link", { name: "Explore the recorded expense walkthrough" }).click();
    await page.waitForURL("**/demo/expenses");
    await page.reload();
    await page.getByRole("heading", { name: "One cent changes the approval route" }).waitFor();
    assert.deepEqual(calls, [], "public pages must not touch the API");
    await page.close();
  }

  const { page, calls, sessions } = await fixture();
  let finish;
  const pendingSession = new Promise((ready) => {
    sessions.push((answer) => new Promise((resolve) => {
      finish = () => resolve(answer(503, { detail: "Synthetic cold-start outage" }));
      ready();
    }));
  });
  await page.goto(app + "/workspace", { waitUntil: "domcontentloaded" });
  await page.getByRole("status").filter({ hasText: "Checking your session" }).waitFor();
  await Promise.race([pendingSession, page.waitForTimeout(5000).then(() => {
    if (!finish) throw new Error("No session request observed");
  })]);
  sessions.push((answer) => answer(503, { detail: "Synthetic persistent outage" }));
  finish();
  await page.getByRole("alert").filter({ hasText: "Couldn’t connect" }).waitFor({ timeout: 12_000 });
  assert.equal(page.url(), app + "/workspace");
  assert.deepEqual(calls, Array.from({ length: 2 }, () => ({ method: "GET", pathname: "/auth/me" })));
  await page.getByRole("button", { name: "Try again" }).click();
  await page.waitForURL("**/login"); // a new 401 really is signed out
  sessions.push((answer) => answer(200, user));
  await page.getByLabel("Email").fill(user.email);
  await page.getByLabel("Password").fill("synthetic-fixture");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByRole("heading", { name: "My requests" }).waitFor();
  await page.close();

  for (const [viewport, response] of [
    [{ width: 1366, height: 768 }, 200],
    [{ width: 390, height: 844 }, 401],
  ]) {
    const cold = await fixture(viewport);
    let releaseRetry;
    cold.sessions.push(
      (answer) => answer(502, { detail: "Synthetic startup" }),
      (answer) => new Promise((resolve) => { releaseRetry = () => resolve(response === 200 ? answer(200, user) : answer(401, { detail: "Not authenticated" })); }),
    );
    await cold.page.goto(app + "/workspace", { waitUntil: "domcontentloaded" });
    await cold.page.getByRole("status").filter({ hasText: "Starting the workspace can take a minute" }).waitFor();
    await cold.page.getByRole("link", { name: "Explore the shared workflow demo" }).waitFor();
    assert.equal(await cold.page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    for (let i = 0; !releaseRetry && i < 120; i++) await cold.page.waitForTimeout(100);
    assert.ok(releaseRetry, "bounded retry was requested");
    assert.deepEqual(cold.calls, Array.from({ length: 2 }, () => ({ method: "GET", pathname: "/auth/me" })));
    releaseRetry();
    if (response === 200) await cold.page.getByRole("heading", { name: "My requests" }).waitFor();
    else await cold.page.waitForURL("**/login");
    assert.equal(cold.calls.filter(call => call.pathname === "/auth/me").length, 2);
    await cold.page.close();
  }
  const deep = await fixture();
  await deep.page.goto(app + "/?expense=recorded-fixture", { waitUntil: "domcontentloaded" });
  await deep.page.waitForURL((url) => url.pathname === "/login" && url.searchParams.get("next") === "/workspace?expense=recorded-fixture");
  deep.sessions.push((answer) => answer(200, user));
  await deep.page.getByLabel("Email").fill(user.email);
  await deep.page.getByLabel("Password").fill("synthetic-fixture");
  await deep.page.getByRole("button", { name: "Sign in", exact: true }).click();
  await deep.page.waitForURL("**/workspace?expense=recorded-fixture");
  await deep.page.goto(app + "/login?next=https://example.test/");
  deep.sessions.push((answer) => answer(200, user));
  await deep.page.getByLabel("Email").fill(user.email);
  await deep.page.getByLabel("Password").fill("synthetic-fixture");
  await deep.page.getByRole("button", { name: "Sign in", exact: true }).click();
  await deep.page.waitForURL("**/workspace");
  await deep.page.close();

  const revise = await fixture();
  revise.sessions.push((answer) => answer(200, user));
  await revise.page.goto(app + "/workspace?expense=revision-fixture");
  await revise.page.getByLabel("Amount (USD)").fill("3000.01");
  await revise.page.getByRole("button", { name: "Resubmit request" }).click();
  await revise.page.getByText("Waiting for Finance", { exact: true }).waitFor();
  await revise.page.getByText(/\$3,000.00 · Policy § 2.1/).waitFor();
  await revise.page.getByText(/\$3,000.01 · Policy § 2.2/).waitFor();
  await revise.page.getByText("Add the mandatory course materials cost.", { exact: true }).waitFor();
  await revise.page.close();

  const admin = await fixture();
  admin.sessions.push(
    (_answer, route) => route.abort("failed"),
    (answer) => answer(200, { ...user, role: "admin" }),
  );
  await admin.page.goto(app + "/admin");
  await admin.page.getByRole("navigation").first().waitFor({ state: "attached", timeout: 12_000 });
  assert.equal(admin.calls.filter((call) => call.pathname === "/auth/me").length, 2);
  assert.equal(new URL(admin.page.url()).pathname, "/admin");
  assert.equal(admin.calls.some((call) => call.pathname === "/admin/expense-backlog"), false);
  await admin.page.getByRole("link", { name: "Expense backlog" }).click();
  await admin.page.getByRole("heading", { name: "Expense backlog" }).waitFor();
  await admin.page.getByRole("alert").filter({ hasText: "Couldn’t load the expense backlog" }).waitFor();
  await admin.page.getByRole("button", { name: "Try again" }).click();
  const loadingRefresh = admin.page.getByRole("button", { name: "Refresh backlog" });
  assert.equal(await loadingRefresh.isDisabled(), true);
  await loadingRefresh.evaluate((button) => { button.click(); button.click(); });
  await admin.page.getByRole("status").getByText("Loading backlog…").waitFor();
  admin.releaseBacklog();
  const backlog = admin.page.getByRole("table", { name: "Unresolved expense requests" });
  await backlog.getByRole("rowheader", { name: /Synthetic training revision/ }).waitFor();
  await backlog.getByText("Employee", { exact: true }).waitFor();
  await backlog.getByText("1d 1h", { exact: true }).waitFor();
  const legacy = backlog.getByRole("row").filter({ hasText: "Unverified legacy stage" });
  assert.equal(await legacy.getByText("Unknown", { exact: true }).count(), 2);
  assert.equal(admin.calls.filter((call) => call.pathname === "/admin/expense-backlog").length, 2);
  const capWarning = admin.page.getByRole("status").filter({ hasText: "Showing 100 unresolved requests" });
  assert.equal(await capWarning.count(), 0);
  await admin.page.getByRole("button", { name: "Refresh backlog" }).click();
  await capWarning.waitFor();
  await capWarning.getByText(/including those with unknown stage age, may not be shown/).waitFor();
  assert.equal(await backlog.getByRole("rowheader").count(), 100);
  assert.equal(admin.calls.filter((call) => call.pathname === "/admin/expense-backlog").length, 3);
  await admin.page.close();
  console.log("PASS: desktop/mobile no-account tour, zero API calls on public pages, session 401/503, retry, and protected role routing");
} finally {
  await browser.close();
}
