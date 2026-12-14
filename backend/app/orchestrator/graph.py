"""
Compiles the manager + specialist graph and exposes the same three
operations engine.py used to (start_run, handle_message,
handle_approval_response) — routes/runs.py calls these exactly as it
called engine.py's before, so the API contract (request/response shapes)
doesn't move at all; only what's behind it does.

Two persistence layers, deliberately not merged:

- `runs` / `run_events` (SQLAlchemy, same tables as before) are the
  client-facing system of record. Every node writes to them explicitly,
  same as engine.py's functions did. This is what GET /runs and
  GET /runs/{id} still read, unchanged.

- LangGraph's PostgresSaver checkpointer is purely internal resume state —
  it's what lets interrupt_for_approval and await_message actually pause
  graph execution and pick back up in a later, unrelated HTTP request
  (verified this works across separate Python processes, not just
  separate function calls in-process, before wiring it in for real).
  Nothing outside this module reads the checkpointer; it is not a
  substitute for run_events and doesn't try to be.
"""
from __future__ import annotations

import json
from typing import Callable

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from pydantic import BaseModel, Field, StrictBool
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.tracing import tracer
from app.core.run_limits import RunBudget, RunStopped
from app.core.run_trace import persist_steps
from app.db.models import Run, RunStatus, RunStep
from app.orchestrator.audit import log_event
from app.orchestrator.expense import WORKFLOW as EXPENSE_WORKFLOW
from app.orchestrator.cards import (
    ApprovalRequestCard, Card, ClarifyingQuestionCard, FinalConfirmationCard,
    PolicyCitationCard, PolicyRuleCard, RoutingDecisionCard, TextCard,
)
from app.orchestrator.graph_state import OrchestratorState
from app.orchestrator.nodes import (
    _FIELD_PATCH_PREFIX, apply_approval_node, approval_summary_node, await_message_node,
    draft_node, escalation_routing_node, intake_node, interrupt_for_approval_node,
    manager_node, policy_research_node, route_after_intake, route_from_manager,
)

# FastAPI dispatches sync route handlers to its threadpool, so concurrent
# requests genuinely run graph.invoke() in parallel OS threads. A single
# raw psycopg connection is not safe for that — pool it instead so each
# concurrent invoke() checks out its own connection.
_checkpointer_pool = ConnectionPool(
    conninfo=get_settings().database_url,
    max_size=10,
    kwargs={"autocommit": True, "row_factory": dict_row},
    open=True,
)
_checkpointer = PostgresSaver(_checkpointer_pool)
_checkpointer.setup()


def _build_graph():
    g = StateGraph(OrchestratorState)
    g.add_node("manager", manager_node)
    g.add_node("intake", intake_node)
    g.add_node("await_message", await_message_node)
    g.add_node("policy_research", policy_research_node)
    g.add_node("draft", draft_node)
    g.add_node("escalation_routing", escalation_routing_node)
    g.add_node("approval_summary", approval_summary_node)
    g.add_node("interrupt_for_approval", interrupt_for_approval_node)
    g.add_node("apply_approval", apply_approval_node)

    g.add_edge(START, "manager")
    g.add_conditional_edges(
        "manager",
        route_from_manager,
        {"intake": "intake", "policy_research": "policy_research", "draft": "draft"},
    )
    g.add_conditional_edges(
        "intake", route_after_intake, {"manager": "manager", "await_message": "await_message"}
    )
    g.add_edge("await_message", "intake")
    g.add_edge("policy_research", "manager")
    # Once a draft exists, the manager is never consulted again -- routing,
    # review, and approval are a fixed pipeline (see MANAGER_SYSTEM_PROMPT),
    # not a decision the manager makes. Both possible destinations
    # (approver or reviewer) pass through approval_summary_node, which is
    # what actually decides whether to call the Approval-Summary Agent.
    g.add_edge("draft", "escalation_routing")
    g.add_edge("escalation_routing", "approval_summary")
    g.add_edge("approval_summary", "interrupt_for_approval")
    g.add_edge("interrupt_for_approval", "apply_approval")
    g.add_edge("apply_approval", END)

    return g.compile(checkpointer=_checkpointer)


_graph = _build_graph()


def _config_for(db: Session, run: Run) -> dict:
    return {
        "configurable": {"thread_id": run.id, "db": db, "run": run},
        # Safety net: the manager's hard cap on retrieval_attempts is the real
        # guarantee against infinite loops, but this bounds worst-case damage
        # from any future routing bug to a clear error instead of a hang.
        "recursion_limit": 50,
    }


def _card_from_interrupt(payload: dict) -> Card:
    kind = payload.get("kind")
    if kind == "clarifying_question":
        return ClarifyingQuestionCard(question=payload["question"], field="unknown")
    if kind == "approval_request":
        citations = [PolicyCitationCard(**c) for c in payload.get("policy_citations", [])]
        evaluation = [PolicyRuleCard(**e) for e in payload.get("policy_evaluation", [])]
        routing_decision = payload.get("routing_decision")
        return ApprovalRequestCard(
            draft=payload["draft"], policy_citations=citations, policy_evaluation=evaluation,
            routing_decision=RoutingDecisionCard(**routing_decision) if routing_decision else None,
            approval_summary=payload.get("approval_summary"),
        )
    raise ValueError(f"Unrecognized interrupt payload kind: {kind!r} in {payload!r}")


def _card_from_final_state(run: Run, result: dict) -> Card:
    if run.status == RunStatus.FINALIZED:
        return FinalConfirmationCard(status="finalized", draft=run.draft)
    if run.status == RunStatus.REJECTED:
        reason = (result.get("approval_decision") or {}).get("reason")
        return FinalConfirmationCard(status="rejected", draft=run.draft, reason=reason)
    raise ValueError(f"Graph completed without interrupting in unexpected status: {run.status}")


class HumanDecision(BaseModel):
    approved: StrictBool
    reason: str | None = Field(default=None, max_length=1500)


def _budget_for(db: Session, run_id: str) -> RunBudget:
    settings = get_settings()
    previous = db.execute(select(RunStep.kind, RunStep.usage).where(RunStep.run_id == run_id))
    budget = RunBudget(settings.agent_max_steps, settings.agent_max_tokens)
    for kind, usage in previous:
        if kind == "graph":
            budget.steps += 1
        if usage:
            budget.record_tokens(usage.get("budget_tokens", usage.get("total_token_count", 0)))
    return budget


def _run_and_translate(db: Session, run: Run, invoke_input, expected: RunStatus) -> Card:
    run_id = run.id
    locked = db.get(Run, run_id, with_for_update=True, populate_existing=True)
    if locked is None or locked.workflow_type == EXPENSE_WORKFLOW or locked.status != expected:
        db.rollback()
        raise ValueError("The run is no longer accepting this action.")

    steps = []
    config = _config_for(db, locked)
    config["configurable"].update(run_steps=steps, run_budget=_budget_for(db, run_id))
    try:
        # Roll back partial node writes while retaining the outer run lock.
        with db.begin_nested(), tracer.start_as_current_span(
            "graph.invoke", record_exception=False, set_status_on_exception=False,
        ) as span:
            span.set_attribute("run.id", run_id)
            result = _graph.invoke(invoke_input, config)
            interrupts = result.get("__interrupt__")
            card = _card_from_interrupt(interrupts[0].value) if interrupts else _card_from_final_state(locked, result)
    except RunStopped as exc:
        locked.status = RunStatus.STOPPED
        log_event(db, locked, "run_stopped", {"reason": str(exc)})
        card = TextCard(content=str(exc))
    except Exception:
        locked.status = RunStatus.STOPPED
        log_event(db, locked, "run_stopped", {"reason": "The workflow could not finish."})
        persist_steps(db, run_id, steps)
        db.commit()
        raise

    persist_steps(db, run_id, steps)
    db.commit()
    return card


def start_run(
    db: Session,
    requester_name: str,
    initial_message: str,
    on_run_created: Callable[[Run], None] | None = None,
    user_id: str | None = None,
) -> tuple[Run, Card]:
    run = Run(requester_name=requester_name, status=RunStatus.GATHERING, draft={}, user_id=user_id)
    db.add(run)
    db.flush()  # get run.id before logging / using it as the graph thread_id
    if on_run_created:
        # Lets a caller (the WS route) register a live-event sink for this
        # run's id before any node runs and starts emitting -- run.id isn't
        # known until this point, so it can't be registered any earlier.
        on_run_created(run)
    log_event(db, run, "run_started", {"initial_message": initial_message})

    initial_state: OrchestratorState = {
        "run_id": run.id,
        "requester_name": requester_name,
        "draft": {},
        "messages": [{"role": "user", "content": initial_message}],
        "retrieval_attempts": 0,
        "retrieved_policies": [],
        "status": RunStatus.GATHERING.value,
    }
    db.commit()
    card = _run_and_translate(db, run, initial_state, RunStatus.GATHERING)
    return run, card


def handle_message(db: Session, run: Run, message: str) -> Card:
    """Resumes a graph paused at await_message (mid-gathering clarifying loop)."""
    if run.status != RunStatus.GATHERING:
        raise ValueError(f"Run {run.id} is not awaiting a message (status={run.status})")
    return _run_and_translate(db, run, Command(resume=message), RunStatus.GATHERING)


def handle_field_patch(db: Session, run: Run, field: str, value) -> Card:
    """Same resume path as handle_message -- the graph is still the only
    writer of run.draft -- but the resume value is a sentinel-prefixed JSON
    string intake_node recognizes and handles without an LLM call (see
    nodes.py's _valid_field_patch). This is what a requester editing a
    proposed form field inline actually sends, instead of free chat text."""
    if run.status != RunStatus.GATHERING:
        raise ValueError(f"Run {run.id} is not accepting field edits (status={run.status})")
    resume_value = _FIELD_PATCH_PREFIX + json.dumps({"field": field, "value": value})
    return _run_and_translate(db, run, Command(resume=resume_value), RunStatus.GATHERING)


def handle_approval_response(
    db: Session, run: Run, approved: bool, reason: str | None, approver_name: str | None = None,
) -> Card:
    """Resumes a graph paused at interrupt_for_approval."""
    if run.status != RunStatus.AWAITING_APPROVAL:
        raise ValueError(f"Run {run.id} is not awaiting approval (status={run.status})")
    decision = HumanDecision(approved=approved, reason=reason)
    return _run_and_translate(
        db, run, Command(resume={
            **decision.model_dump(), "approver_name": approver_name,
            "authorization_run_id": run.id, "authorized_action": "finalize_request" if approved else "decline_request",
        }), RunStatus.AWAITING_APPROVAL,
    )
