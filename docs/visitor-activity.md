# AX public visitor activity (local release candidate; opt-in)

## Why this exists
AX's public replay deliberately does not require a backend request, identity, or model call. The admin Visitor activity tab adds optional public-page event observations, not an identity tracker. With tracking disabled by default, the public replay remains API-free. Enabling it sends one best-effort first-party analytics POST per landing/demo mount, never a model call; it can awaken a sleeping Render API and add normal included plan traffic/DB work. Do not enable or promise zero incremental spend without reviewing plan quotas and the privacy notice first.

## Privacy boundary
Only public `/` and `/demo`. Each event holds server UTC minute, page category and an allowlisted broad referral bucket (GitHub, LinkedIn, HH, Google/mail, internal, other, direct/unknown). Browser strips all arbitrary names, full referrer URLs, paths and search strings before transmission; backend validates the exact two fields. No cookies are sent with the collector, no account name/email/IDs, customer/workflow records, fingerprints, IPs, user-agent or full locations. Global Privacy Control and Do Not Track suppress collection. Infrastructure access logging can still contain ordinary connection information under its own policy; this telemetry does not query or copy it, and application tracing excludes the collector route. Country and masked IP network are **unknown**: Render's public endpoint cannot establish trustworthy original client metadata from arbitrary forwarded headers. Never infer a person, employer, source purpose, exact location or a unique count from these events. Referrals are unverified browser signals; counts may include repeated, automated or internal tests.

A future trusted coarse-country/masked-prefix extension needs a separately approved, authenticated and replay-protected first-party edge relay with a verified provider header boundary, plus privacy review. No raw addresses, new tracking IDs or enrichment.

## Abuse/storage controls
- Strict Origin allowlist, POST JSON only, 512-byte bound even for streamed body, fixed values and fail-closed validation.
- 20 attempts per minute per worker; PostgreSQL transaction advisory lock serializes a durable caps of 20 accepted events per UTC minute and 500 accepted events per UTC day across all workers/replicas. This is a shared abuse/cost ceiling, not a unique visitor count.
- Separate `ax_visitors_private` schema, not part of the public Data API; no public/anon/authenticated schema/table/sequence privileges and no joins to account or run tables. New schema created only by normal seed when enabled; startup and accepted traffic purge entries older than 14 days, even startup after disable. No scheduled keep-awake cleanup: physical purging occurs at the next startup/ingest if inactive; admin query never returns entries outside 14 days.
- Admin endpoint uses existing authenticated admin dependency, including demo-domain admin rejection, no-store output, last 100 events. No deletion UI, no auto-polling, no query/filters revealing private fields. Disabled and empty states are explicit.
- DB unavailability doesn't prevent demo rendering. No retries.

## Controlled release (not executed here)
Await Jan 1 CI quota verification, independent exact-commit review and release approval. Keep both flags off until owner authorizes the scope and confirms privacy/retention. To activate later on approved infrastructure, set backend `VISITOR_ACTIVITY_ENABLED=true` with existing exact `ALLOWED_ORIGINS` and frontend build `NEXT_PUBLIC_VISITOR_ACTIVITY=true`; no new service or provider. Backend's existing seed creates the private storage; do not run that command against production during local verification. Confirm schema grants and signed-out/authorized UI with synthetic test observations only. Turning either flag off stops new collection; disable backend as well to stop previously built clients. Check storage retention and plan usage. Historical visits cannot be reconstructed.

## Tests
- `cd backend && python -m unittest tests.test_visitor_activity -v`
- `cd backend && PYTHON=python bash scripts/check_visitor_storage.sh` (dedicated local Unix-socket temporary database only); private schema, privilege checks, minute/day quota races and pruning.
- `cd frontend && NEXT_PUBLIC_VISITOR_ACTIVITY=false npm run build`, run app locally on port 3016, then `node tests/visitor-activity.mjs`. Repeat with frontend opt-in build and `AX_TEST_VISITOR_ENABLED=true node tests/visitor-activity.mjs` using intercepted synthetic API only. Do not use a production host or real credentials.
