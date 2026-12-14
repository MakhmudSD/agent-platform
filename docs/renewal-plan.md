# AX Platform renewal plan

## Product direction

Build a policy-backed approval workspace for conference and training expenses. An employee describes the purchase, confirms the facts, and submits it. A budget owner or policy specialist sees the amount, applicable rules, and original evidence before deciding. The requester can fix a returned request and see the eventual decision on the same record.

Start with one fictional company and one expense workflow. The employee and approver are the daily users. The business owner is an internal operations or finance lead who wants fewer incomplete requests and a review trail they can use. Treat this as a portfolio and consulting demonstration of a deployable single-organization pilot. Validate demand and workflow fit with finance or ops reviewers before investing in integrations or a self-serve product.

Measure median hands-on preparation and review time, first-pass completeness, and correction loops per request. Compare the existing experience and the redesigned one with the same cases and paired reviewers where possible. Record the sample and method. Use synthetic requests in the public demo and identify the downstream receipt as simulated.

## Current system and priorities

The repo already has a real foundation in LangGraph interrupts, Postgres checkpoints, role queues, structured request cards, a persisted timeline, hybrid retrieval, and per-node token events. Keep those capabilities and use the upgrade to reduce how much code and model work they require.

| Priority | Current evidence | Renewal decision |
| --- | --- | --- |
| P0 · Evidence and routing | The draft discards policy judged irrelevant, while the approval event and interrupt still build citations from the retrieved list. Approver detail uses citation count to label the policy review. The model selects the destination role, and invalid output defaults to ordinary approval. [Policy nodes](../backend/app/orchestrator/nodes.py#L493), [approver view](../frontend/src/components/ApproverDetail.tsx#L89) | Publish one verified evidence set. Use explicit policy outcomes and deterministic queue rules. Send missing, conflicting, and ambiguous policy to specialist review. |
| P0 · Decision semantics | The UI says “Send back,” but submits a boolean false that moves the graph to terminal rejection. [Approver action](../frontend/src/components/ApproverDetail.tsx#L116), [decision node](../backend/app/orchestrator/nodes.py#L707) | Define Approve, Request changes, and Decline as separate actions. A revision returns to the requester on the same record. Bind approvals to the exact submitted revision. |
| P0 · Resume reliability | The checkpointer uses an independent connection pool. SQLAlchemy commits the business record after graph invocation. Live audit hints are emitted before the commit. This creates a failure window that the local unit suite does not exercise against real Postgres. [Graph](../backend/app/orchestrator/graph.py#L50), [audit](../backend/app/orchestrator/audit.py#L14) | Serialize actions per run, make them idempotent, and reconcile checkpoint progress against committed business actions on retry. Render persisted milestones and rehydrate after reconnect. |
| P1 · Latency and orchestration | Intake has a useful deterministic fast path, but complete requests can go through model-based manager decisions, relevance grading, drafting, escalation, and a summary in sequence. The adapter can stream raw JSON fragments and retry a partially emitted response. [Manager](../backend/app/orchestrator/nodes.py#L99), [model adapter](../backend/app/services/llm.py#L49) | Keep model calls for language extraction and, only if measured to help, complex evidence matching. Use verified state updates for progress. Compose an approval brief from confirmed fields and evaluated rules. |
| P1 · Retrieval | Five seeded policy docs drive the demo. Search reads and tokenizes all documents per query, ranks even zero-match lexical candidates, and returns whole documents. Evidence validation checks that text occurs somewhere in the supplied excerpts. Multiple binding findings can be relabeled as passed. [Retrieval](../backend/app/services/retrieval.py#L59), [evidence validation](../backend/app/orchestrator/nodes.py#L454) | Store stable clause IDs and effective versions, return applicable clauses, and keep every material finding. A quote must resolve to its original clause and support the specific claim displayed. |
| P1 · Code ownership | The 1,052-line app route combines socket events, audit replay, data loading, requester and reviewer presentation, and the composer. The graph module and route handlers share the same database entities and pass them into nodes. [Main route](../frontend/src/app/%28app%29/page.tsx#L132), [graph configuration](../backend/app/orchestrator/graph.py#L104) | Give transport, workflow commands, domain decisions, and screen rendering clear owners. Migrate one flow at a time and reuse existing form and evidence components where they fit. |
| P1 · Release and operations | The repo documents a free-tier cold start and cross-site cookie workaround. Uploads use the app filesystem, and seed scripts include schema changes. [Hosting](../README.md), [uploads](../backend/app/routes/runs.py#L144), [seed script](../backend/app/data/seed.py#L30) | Add versioned migrations, a reproducible test environment, an always-on demo API and first-party auth routing. Use private durable storage if the showcased workflow needs attachments. |

## Design direction

The current source already defines a high-emphasis approval action, an amount hero, an evidence column, and an editable draft. The redesign should carry that structure into the requester experience and give reviewers enough context to act without reading the full chat. Move agent education and diagnostic detail out of the task’s primary path.

**Visual direction.** Keep Instrument Sans for interface text and reserve IBM Plex Mono for request IDs and timestamps. Use a warm neutral canvas, white work surfaces, deep ink, restrained teal actions, and semantic indicators paired with text. Design around amount, policy outcome, owner, and next action. Use line height and spacing to separate findings from quoted source content.

| Surface | Hierarchy and behavior |
| --- | --- |
| Requests and new request | Lead with “New expense request” and a realistic example. Show active requests with amount, status, owner, and next action. Put the request draft beside the intake conversation on desktop and below the active prompt on mobile. Mark fields that the employee needs to confirm. Let the employee review before submission. |
| Request detail | Keep a stable header with requested amount, current status, and who acts next. Present the draft, evidence, and history in that order. Use task milestones such as “Checking expense policy,” “Waiting for your confirmation,” and “Assigned to Finance.” Make stalled work reloadable or retryable with a specific explanation. |
| Review queue and decision | Show amount, age, policy outcome, and waiting party on queue rows. Lead the detail with the decision brief and any exceptions. Keep the exact supporting clause a click away. Use distinct controls for Approve, Request changes, and Decline. Request a reason for revision or decline and show the confirmed decision in the timeline. |
| Evidence drawer | Show document title, section, revision, effective date, and the highlighted clause. Separate “Applicable rule found,” “Exception found,” and “Needs policy review.” Put other search results behind diagnostics. Prioritize access to the exact evidence over displaying a model confidence label. |
| Demo entry and receipt | Give the portfolio visitor a seeded requester-to-approver walkthrough with isolated demo sessions or a scoped role switch. Show a clearly marked simulated receipt and a versioned decision history. Provide a read-only example for immediate browsing. |

Prototype desktop and mobile for a happy path, an above-limit request, a missing-policy case, and a returned-for-changes case. Include disconnect/retry and already-decided states. Test whether an employee can submit without guidance and whether a reviewer can explain the decision and open its source. Aim for WCAG 2.2 AA across keyboard actions, drawer focus and return, contrast, and status announcements. Use Figma for the shared prototype when the connector is available. Stitch is optional for exploring visual directions. [WCAG 2.2](https://www.w3.org/TR/WCAG22/)

## Target architecture

Keep Next.js, FastAPI, LangGraph, and Postgres as one application with explicit boundaries. Use LangGraph for pause, resume, and the revision loop. Use Postgres business records for decisions and queryable audit history. Keep agent suggestions separate from rules that affect authorization, money, or status.

```text
Transport: HTTP commands and committed progress updates
       |
Request application service: authorize, validate revision, serialize, record
       |
LangGraph: extract → confirm → retrieve → evaluate → human decision
             ↑                                 request changes ──┘
       |
Adapters: Gemini, policy search, Postgres checkpoints and records
```

- Reuse the existing request, graph, retrieval, and card entry points. Add one typed request draft and explicit command payloads for messages, field edits, submission, and decisions. Replace the embedded field-edit string sentinel for new runs. Use decimal amounts with currency and validate dates, monetary inputs, and required fields before evaluation.
- Give HTTP and WebSocket a shared command path during migration. Start with the existing WebSocket for progress and a detail refetch on reconnect. Use per-command IDs and per-run serialization to prevent duplicate decisions across tabs, network retries, and processes. Persist business events and state together. Reconcile graph checkpoints with the stored action and expected revision after interruption. Keep the existing graph version available for paused runs or explicitly drain them before changing node IDs, with a migration or archival plan for persisted records. [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence), [interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- Put workflow decisions in plain Python functions with typed inputs. Keep graph node bodies focused on calls and transitions. Use a stable evidence/result schema for workspaces, history, and cards. Derive repeated labels, status, and action availability from that contract. Add run and notification records through the existing audit module.
- On the frontend, keep navigation and loading in route components. Extract a requester workspace and review workspace. Share request facts, evidence, timeline, and action components. Use one event-to-view-state projection for live updates and rehydration. Check the owner's `veloura-perfume` repo for component conventions before implementation. Upgrade Next.js and React on a compatibility branch, enable the React Compiler, and validate build and interaction behavior. Name event handler arguments `e`. [Next.js React Compiler](https://nextjs.org/docs/app/api-reference/config/next-config-js/reactCompiler)
- Pin a reproducible Python toolchain and dependency set. Migrate generation and embedding to `google-genai` through the existing adapters. Smoke-test model IDs, token reporting, timeout and retry behavior, and query embedding compatibility before switching. If the embedding model, task type, or dimensions change, version and rebuild the index before cutover. [Google Gen AI SDK migration](https://aistudio.google.com/docs/migrate)
- Use migrations, structured error handling, readiness and recovery checks, trace correlation, and privacy-conscious diagnostics. Use a first-party domain strategy, test authorized sessions across browsers, limit demo usage and provider spend, and run restore and rollout rehearsals. Keep demo data isolated and resettable. Add a worker, external broker, or more storage infrastructure only when a measured workload needs it.

## Retrieval, hallucination, and tuning

1. Create a versioned synthetic policy corpus with clause IDs, section titles, effective dates, and deliberate variants such as an expired threshold and a combined exception. Author the rule table for the first workflow with the same clause references. Compare the request amount and policy thresholds in code, including currency and exact boundaries. Ambiguity and evidence gaps have explicit outcomes.
2. Establish a lexical baseline, vector baseline, and existing hybrid baseline on the same cases. Filter by category and effective policy metadata before ranking. Use Postgres full-text search and pgvector within the filtered set if hybrid improves evidence recall. Preserve rank scores for diagnosis. Add reranking or a bounded reformulation only if the evaluated misses justify it.
3. Validate each extracted field and citation. Persist source ID, version, and quote span for the evidence shown to reviewers. Preserve user-confirmed facts through draft generation and route decisions. Where uncertainty remains, ask for the missing fact or hand off to a reviewer. Keep policy content and uploads as untrusted inputs to any model, and limit model outputs to validated structured suggestions.
4. Start with 60–100 synthetic, hand-labeled examples, with a held-out split by scenario family. Cover incomplete requests, thresholds, irrelevant and expired documents, conflicting clauses, citation support, changes after submission, and provider failure. Score route accuracy, extraction exact match, evidence recall, supported claims, and abstention separately. Compare prompts and smaller models first. Consider fine-tuning only if a stable extraction or categorization error persists after that comparison and enough representative labeled examples exist. Advance a tuned model only if held-out quality, cost, and latency justify it.

## Delivery order and release criteria

| Phase | Deliverable and check |
| --- | --- |
| 1 · Baseline and prototype | Capture the current happy path, mismatch, and false “send back” flow. Record model calls, p50/p95 latency, costs, and failure modes across a fixed test set. Prototype the requester and reviewer views in parallel. Agree on a small set of policy cases and validate the first prototype with representative reviewers. |
| 2 · Trustworthy vertical slice | Ship typed draft confirmation, versioned citations, deterministic route rules, explicit decisions, and request revision through existing routes. Prove the old and new run behavior with fixture checks. In staging with Postgres, test competing decisions, restart during work and during approval, replay after an uncertain response, and duplicates of notifications and audit actions. |
| 3 · Redesigned workspace | Ship the new requester and review workflows with recoverable progress, clickable evidence, and responsive layouts. Compare the model-call budget and task performance with the baseline. Protect typed contract and visual state with integration and browser checks for the main flow and its high-risk branches. |
| 4 · Deploy and publish | Run cross-browser login, role and attachment access, staging restore, demo isolation, and budget smoke checks. Publish a live walkthrough, a 90-second video, architecture diagram, and a case study with measured before/after results. Lead with the product interaction and evidence-backed decisions, then show the graph, safeguards, and trade-offs. |

Proposed launch targets, to adjust after the baseline:

- **Reliability:** One committed decision per submitted revision, zero duplicate notifications on repeat delivery, and correct resume/reload in the staging failure scenarios. Pending revisions remain usable across deploys.
- **Trust:** All displayed policy quotes resolve to the exact stored source versions. Zero silent approval routes on the held-out missing/conflicting policy cases. Start with at least 95% evidence recall at five and 98% confirmed money/date/category extraction accuracy on the labeled set. Publish case counts and report results by error type.
- **Performance:** Warm p95 under 1 second for an acknowledged action and under 8 seconds from enough confirmed facts to a ready policy-backed draft or explicit review-needed result. Measure app, DB, embedding, model, retry, and cold starts separately. Target one generation call for straightforward free-text intake and no calls for a typed edit or human approval. Record provider spend per completed request.
- **Usability:** At least four of five usability participants complete their assigned requester or reviewer task unaided and can identify who acts next. A reviewer can open the exact clause from the decision view. Keyboard users can complete the full flow on desktop and progress announcements work with a screen reader.

## Review scope

Reviewed the current working tree, including its in-progress auth and upload hardening. The frontend TypeScript check and 101 backend unit and API tests passed. The suite uses mocks for graph/provider behavior, so live latency, retrieval accuracy, Postgres recovery and deployment behavior still need measurement. The design review is based on frontend source. This plan includes a design brief and prototype scope.
