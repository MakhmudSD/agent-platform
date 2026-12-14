# Expense pre-approval release

The workspace at `/` supports employee submission, Budget Owner decisions, and Finance exceptions. Existing requests stay available from Legacy chat and its history. Expense requests use the existing Postgres tables and a separate workflow type. They retain a chronological decision and submission log. The $3,000 USD rule is a fictional, versioned demo policy. Pending items are assigned to role queues.

## Hosting

The Vercel project is `agent-platform` and uses the `frontend` directory. Set `NEXT_PUBLIC_API_URL` to the hosted Render API and `AX_FIRST_PARTY_API=true` before building. The first-party API proxy keeps the session cookie on Vercel. Legacy chat obtains a short-lived WebSocket ticket and connects directly to Render. The Render Blueprint builds from the repo root and starts FastAPI in `backend`. Set the Postgres session-pooler URL in Render and seed the three demo roles with a private demo password. Enter the model key in Render to enable “Suggest details.” Manual submissions and decisions work without the model key. The new policy is evaluated in code. Legacy policy search needs its own embedding index and configured provider.

Configure the exact Vercel origins in Render, including any preview domain used for authenticated testing. Check host and cookie behavior on Vercel before promoting. Confirm the health endpoint, employee submission, Finance handoff, budget decision, and revision from separate sessions. Verify the production deployment refers to the intended release SHA.
