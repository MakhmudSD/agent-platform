# AX Platform

Internal-ops agent orchestration platform: employees describe a request in
plain language, a LangGraph orchestrator routes it through policy retrieval,
drafting, and role-based approval (Requester → Approver/Reviewer → Admin),
with every state transition persisted to Postgres — not an in-memory demo.

**Live**: [agent-platform-sooty.vercel.app](https://agent-platform-sooty.vercel.app)

**No-account tour**: [Explore the sample decision paths](https://agent-platform-sooty.vercel.app/demo) or [read the current workflow guide](https://agent-platform-sooty.vercel.app/help). The tour is read-only, runs without a backend or model call, and uses synthetic records.

Backend API: [Render health](https://ax-platform-backend-vnv0.onrender.com/health)
Demo accounts (seeded with the password set in `DEMO_ACCOUNT_PASSWORD`): `requester@acme-demo.com` ·
`approver@acme-demo.com` · `reviewer@acme-demo.com`

> Backend is on Render's free tier, which spins down after ~15 min idle —
> the first request after a quiet period can take up to ~50s to wake up.
> That's a hosting-tier tradeoff, not a bug.

## Architecture

```
┌─────────────────┐      HTTPS       ┌──────────────────────┐      ┌───────────────────┐
│  Next.js / React │ ───────────────▶│  FastAPI backend      │─────▶│  Postgres (Supabase)│
│  Vercel          │◀─────────────── │  Render               │◀─────│  session pooler,    │
│                  │  session cookie │  LangGraph orchestrator│      │  pgvector          │
└─────────────────┘  (cross-site)    └──────────┬───────────┘      └───────────────────┘
                                                  │
                                                  ▼
                                        Gemini 3.6 Flash
                                        (gemini-3.6-flash, pinned)
```

Frontend and backend are deployed to **different domains**, which matters —
see the incident writeup below.

## What it does

- **Requester**: describes a request in natural language; the orchestrator
  asks clarifying questions, retrieves relevant policy (hybrid BM25 +
  pgvector + RRF over a seeded policy corpus), drafts a structured request,
  and routes it to an approver or a specialist reviewer based on policy
  rules (with a visible routing rationale and confidence).
- **Approver / Reviewer**: sees the full transcript, policy citations, and
  an AI-generated approval summary; approves or sends back with a reason.
- **Admin**: separate console (`/admin`) — user management (create, change
  role, delete, with lockout guards against self-demotion and deleting the
  last admin), all requests across every account, real per-node/per-day
  token usage and cost (USD + KRW, derived from actual `token_usage`
  events, not estimated), and conversation feedback (thumbs up/down with
  admin replies that notify the original rater). The read-only Expense backlog
  shows the oldest known unresolved stage first, the responsible role, and stage age
  at the last refresh. Stage age is derived from versioned expense actions,
  not record edits; incomplete histories show unknown and sort last. No polling,
  assignment, or reminders are added.
- Every role gets a notification feed, per-type notification preferences,
  a per-agent "user guide" explainer (modal + standalone `/help` page), and
  folder-based conversation organization.

## Stack

- **Backend**: FastAPI, SQLAlchemy, LangGraph (suspend/resume state machine
  persisted to Postgres — a rejected/approved run's full history survives a
  server restart), `gemini-3.6-flash` pinned to a dated model name (not a
  floating alias — see `core/config.py` for why), JWT session auth via
  httpOnly cookie, bcrypt password hashing.
- **Frontend**: Next.js App Router, TypeScript, Tailwind.
- **Data**: Postgres with `pgvector`, hosted on Supabase (free tier, IPv4
  session pooler — Render's free tier can't reach Supabase's direct IPv6
  endpoint).
- **Hosting**: Vercel (frontend) + Render (backend) + Supabase (Postgres),
  all free tier.

## Incident: cross-site session cookies (found and fixed during this deploy)

**What broke**: after splitting the frontend (Vercel) and backend (Render)
onto separate domains, login appeared to succeed — the response set a
session cookie — but every subsequent authenticated request came back
`401`/"Not authenticated," including on the admin console.

**Root cause**: the session cookie was set with `SameSite=Lax`. Browsers
only attach `Lax` cookies on same-site requests (or top-level navigations);
a `fetch(..., { credentials: "include" })` call from `agent-platform-sooty.
vercel.app` to `ax-platform-backend.onrender.com` is cross-site, so the
cookie was silently dropped on every API call after the initial login
response set it. Locally this never surfaced because frontend and backend
both ran on `localhost` (same-site by the browser's definition).

**Fix**: added a `COOKIE_SECURE` setting, gated by environment. When true
(set on Render), the cookie is issued as `SameSite=None; Secure` — the only
combination browsers honor for cross-site requests, and `Secure` is only
valid because both hosts are HTTPS. Local dev keeps the default
`SameSite=Lax` / non-secure cookie, since `localhost` over plain HTTP would
reject a `Secure` cookie outright. `logout`'s `delete_cookie` was updated to
match the same attributes — mismatched `SameSite`/`Secure` on delete can
leave a cookie that a browser won't actually clear.

## Known limitations

**One session per browser profile**: session auth is an httpOnly cookie
(`backend/app/routes/auth.py`), which the browser scopes to the origin, not
the tab. Logging in as a second role (e.g. Approver) in a new tab overwrites
the session for every tab of that profile — a Requester tab left open will
silently start showing the Approver's context on its next request. This is
a platform constraint, not a bug: no frontend change makes two httpOnly
cookies coexist for one origin across tabs of the same profile. Testing or
demoing multiple roles concurrently requires separate browser profiles or
incognito windows.

## Run it locally

### 1. Database
Postgres with the `pgvector` extension. A free Supabase project works, or
local Postgres with the extension enabled.

### 2. Backend
```bash
cd backend
cp .env.example .env   # DATABASE_URL, GEMINI_API_KEY, JWT_SECRET_KEY
pip install -r requirements.txt
python -m app.data.seed    # creates tables, seeds demo accounts + policy corpus
uvicorn app.main:app --reload --port 8000
```

### 3. Frontend
```bash
cd frontend
cp .env.local.example .env.local   # NEXT_PUBLIC_API_URL=http://localhost:8000
npm install
npm run dev
```

Open `http://localhost:3000`. Try: *"I need to expense a conference ticket,
about $2400"* — the agent asks a clarifying question, retrieves the
relevant mock policy, drafts a structured request, and stops for approval.

## Validate a change

GitHub Actions runs the offline backend regressions and a frontend production
build with a mocked-browser queue test on pull requests targeting `main`
and pushes to `main`. No deployment
credentials, hosted database, or Gemini API key are used. The workflow does
not deploy either app.

To run the same core checks locally, use a clean checkout with no backend
`.env` (or any production settings exported):

```bash
cd backend
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -t . -v

cd ../frontend
npm ci
npm run build
npx playwright install chromium
npm run start -- --hostname 127.0.0.1 --port 3000
```

With the local build running, run `node tests/expense-queue.mjs` and `node tests/public-walkthrough.mjs` from
`frontend/`. All API responses in this browser test are synthetic.

The separate [evaluation harness](evals/agent/README.md) exercises the full
LangGraph workflow with a dedicated local database. Its live lane is opt-in
and can incur model charges.

### Regenerate the public API replay

With PostgreSQL server binaries (`pg_config`, `initdb`) installed and the backend
test dependencies available, run from the repository root:

```bash
bash backend/scripts/record_expense.sh > frontend/src/content/expense-demo.json
```

The script starts a private temporary PostgreSQL cluster on a Unix socket
and checks real FastAPI auth, expenses and admin routes with synthetic
identities. It closes the database and removes it on exit. CI regenerates it
and checks for drift. The recording covers deterministic routing, human
decisions as synthetic role actions, readback, access boundaries, retry
idempotency, stale versions and a mocked suggestion timeout. It does not run
live Gemini calls, use production accounts, send real notifications, or
exercise the full hosted stack.

## What's real vs. what's mocked
- **Real**: the state machine, suspend/resume persistence, hybrid
  retrieval, structured card protocol, audit trail, admin console, cost
  tracking, notifications, live deployment.
- **Mocked**: the policy corpus (5 seeded company policies) and the
  "submission" step (finalizing changes status; no real downstream ERP/HR
  system to submit into).

Full original MVP scope: `docs/mvp-spec.md`.
