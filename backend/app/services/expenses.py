from datetime import datetime, timezone
from uuid import UUID

from langsmith import tracing_context
from pydantic import BaseModel
from sqlalchemy import Numeric, and_, case, cast, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Run, RunEvent, RunStatus, User
from app.core.run_trace import collect, persist_steps, trace_step
from app.orchestrator.audit import log_event, notify
from app.orchestrator.expense import (
    WORKFLOW, Action, ExpenseCommand, ExpenseDetails, PolicyEvidence, Status, expense_graph,
)


class ExpenseConflict(ValueError):
    pass


class ExpenseAccessError(ValueError):
    pass


class ExpenseView(BaseModel):
    id: UUID
    requester: str
    status: Status
    version: int
    details: ExpenseDetails
    evidence: PolicyEvidence
    note: str | None
    finance_note: str | None
    updated_at: datetime


class TimelineEntry(BaseModel):
    action: Action
    actor: str
    note: str | None
    created_at: datetime
    submitted_details: ExpenseDetails | None = None
    policy_evidence: PolicyEvidence | None = None


class ExpenseRecord(ExpenseView):
    timeline: list[TimelineEntry]


_DATABASE_STATUS = {
    "budget_owner": (RunStatus.AWAITING_APPROVAL, "approver"),
    "finance": (RunStatus.AWAITING_APPROVAL, "reviewer"),
    "changes_requested": (RunStatus.GATHERING, None),
    "approved": (RunStatus.FINALIZED, "approver"),
    "declined": (RunStatus.REJECTED, "approver"),
}


# Display labels describe the queue owning the current stage, not an assigned person.
_PENDING_ROLES = {
    "budget_owner": "Budget Owner",
    "finance": "Finance",
    "changes_requested": "Employee",
}


class ExpenseBacklogRow(BaseModel):
    id: UUID
    title: str
    requester: str
    stage: Status
    responsible_role: str
    stage_entered_at: datetime | None
    last_updated_at: datetime  # Retained for deployed clients during rollout.


def _event_version(value):
    # Never cast historical malformed JSON. Numeric handles very large
    # integral values without PostgreSQL integer overflow.
    text = value.astext
    return case(
        (and_(func.jsonb_typeof(value) == "number", text.op("~")(r"^[1-9][0-9]*$")), cast(text, Numeric)),
    )


def expense_backlog(db: Session) -> list[ExpenseBacklogRow]:
    # Compute the age before the global 100-row limit: unrelated updates
    # cannot push the oldest pending stage out of the visible backlog.
    active_statuses = {_DATABASE_STATUS[stage][0] for stage in _PENDING_ROLES}
    pending = select(
        Run.id,
        Run.draft["expense_status"].astext.label("stage"),
        _event_version(Run.draft["version"]).label("version"),
    ).where(
        Run.workflow_type == WORKFLOW,
        Run.status.in_(active_statuses),
        Run.draft["expense_status"].astext.in_(_PENDING_ROLES),
    ).cte("pending_expenses")

    action = RunEvent.payload["action"].astext
    outcome = RunEvent.payload["policy_evidence"]["outcome"].astext
    # These are the persisted historical actions, including before the stage
    # age view existed. Do not interpret arbitrary audit events as decisions.
    event_stage = case(
        (and_(action == "submit", outcome == "standard"), "budget_owner"),
        (and_(action == "submit", outcome == "exception"), "finance"),
        (action == "request_changes", "changes_requested"),
        (action == "resolve_exception", "budget_owner"),
        (action == "approve", "approved"),
        (action == "decline", "declined"),
    )
    expense_events = select(
        RunEvent.id, RunEvent.run_id, RunEvent.created_at,
        _event_version(RunEvent.payload["version"]).label("version"),
        event_stage.label("stage"), action.label("action"),
    ).join(pending, pending.c.id == RunEvent.run_id).where(
        RunEvent.event_type == "expense_action",
    ).cte("expense_events")

    event = expense_events.c
    chronological = (event.created_at.asc().nulls_last(), event.version.asc().nulls_last(), event.id.asc())
    newest_first = (event.created_at.desc().nulls_first(), event.version.desc().nulls_first(), event.id.desc())
    ordered = select(
        event.run_id, event.created_at, event.stage, event.version, event.action,
        func.row_number().over(partition_by=event.run_id, order_by=newest_first).label("newest"),
        func.lag(event.stage).over(partition_by=event.run_id, order_by=chronological).label("previous"),
        func.lag(event.version).over(partition_by=event.run_id, order_by=chronological).label("previous_version"),
    ).cte("ordered_expense_actions")

    current = ordered.c
    expected_version = func.coalesce(current.previous_version, 0) + 1
    valid_chain = and_(
        current.stage.is_not(None), current.created_at.is_not(None), current.version.is_not(None),
        current.version == expected_version,
        or_(current.version > 1, current.action == "submit"),
    )
    history = select(
        current.run_id,
        func.bool_and(func.coalesce(valid_chain, False)).label("trusted"),
        func.max(case((current.newest == 1, current.version))).label("latest_version"),
        func.max(case((current.newest == 1, current.stage))).label("latest_stage"),
        func.max(case(
            (current.stage.is_distinct_from(current.previous), current.created_at),
        )).label("stage_entry"),
    ).group_by(current.run_id).cte("expense_transition_history")

    stage_entered = case((and_(
        history.c.trusted,
        history.c.latest_version == pending.c.version,
        history.c.latest_stage == pending.c.stage,
    ), history.c.stage_entry)).label("stage_entered")
    rows = db.execute(select(Run, stage_entered).join(pending, pending.c.id == Run.id).outerjoin(
        history, history.c.run_id == Run.id,
    ).order_by(stage_entered.asc().nulls_last(), Run.id.asc()).limit(100))
    return [ExpenseBacklogRow(
        id=run.id, title=run.draft["details"]["title"], requester=run.requester_name,
        stage=run.draft["expense_status"], responsible_role=_PENDING_ROLES[run.draft["expense_status"]],
        stage_entered_at=started, last_updated_at=run.updated_at,
    ) for run, started in rows]


def _visible_runs(user: User):
    stmt = select(Run).where(Run.workflow_type == WORKFLOW)
    if user.role.value == "admin":
        return stmt
    if user.role.value not in ("approver", "reviewer"):
        return stmt.where(Run.user_id == user.id)
    return stmt.where(or_(Run.user_id == user.id, Run.routed_to == user.role.value))


def list_expenses(db: Session, user: User) -> list[ExpenseView]:
    runs = db.scalars(_visible_runs(user).order_by(Run.updated_at.desc()).limit(100))
    return [_view(run) for run in runs]


def get_expense(db: Session, user: User, expense_id: UUID) -> ExpenseRecord:
    run = db.scalar(_visible_runs(user).where(Run.id == str(expense_id)))
    if run is None:
        raise ExpenseAccessError("Expense request not found.")
    return _record(run)


def _view(run: Run) -> ExpenseView:
    return ExpenseView(
        id=run.id,
        requester=run.requester_name,
        status=run.draft["expense_status"],
        version=run.draft["version"],
        details=run.draft["details"],
        evidence=run.draft["evidence"],
        note=run.draft.get("note"),
        finance_note=run.draft.get("finance_note"),
        updated_at=run.updated_at,
    )


def _record(run: Run) -> ExpenseRecord:
    timeline = [
        TimelineEntry(created_at=event.created_at, **event.payload)
        for event in run.events if event.event_type == "expense_action"
    ]
    return ExpenseRecord(**_view(run).model_dump(), timeline=timeline)


def create_expense(db: Session, user: User, expense_id: UUID, details: ExpenseDetails) -> ExpenseRecord:
    run = Run(id=str(expense_id), workflow_type=WORKFLOW, requester_name=user.name, user_id=user.id, draft={})
    db.add(run)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(Run).where(
            Run.id == str(expense_id), Run.user_id == user.id, Run.workflow_type == WORKFLOW,
        ))
        if existing and existing.events and existing.events[0].payload.get("submitted_details") == details.model_dump(mode="json"):
            return _record(existing)
        raise ExpenseConflict("This submission ID is already in use.") from None
    return _apply(db, run, user, "submit", details=details)


def apply_command(db: Session, user: User, expense_id: UUID, command: ExpenseCommand) -> ExpenseRecord:
    run = db.scalar(
        _visible_runs(user).where(Run.id == str(expense_id)).with_for_update()
    )
    if run is None:
        raise ExpenseAccessError("Expense request not found.")
    if run.draft["version"] != command.version:
        raise ExpenseConflict("This expense changed. Reload it before taking another action.")

    status = run.draft["expense_status"]
    is_owner = run.user_id == user.id
    role = user.role.value
    if command.action == "submit":
        allowed = is_owner and status == "changes_requested"
    elif command.action == "resolve_exception":
        allowed = role == "reviewer" and not is_owner and status == "finance"
    else:
        allowed = role == "approver" and not is_owner and status == "budget_owner"
    if not allowed:
        raise ExpenseConflict("This action is unavailable for the current request and role.")
    if command.action == "submit" and command.details is None:
        raise ExpenseConflict("Enter the revised expense before submitting.")
    if command.action in ("request_changes", "decline", "resolve_exception") and command.note is None:
        raise ExpenseConflict("Add a reason before continuing.")
    return _apply(db, run, user, command.action, command.note, command.details)


def _apply(
    db: Session, run: Run, user: User, action: Action,
    note: str | None = None, details: ExpenseDetails | None = None,
) -> ExpenseRecord:
    previous = run.draft
    expense = details if action == "submit" else ExpenseDetails.model_validate(previous["details"])
    steps = []
    with tracing_context(enabled=False), collect(steps), trace_step(
        "graph", "expense_command", arguments={"action": action, "actor": user.name}
    ) as step:
        result = expense_graph.invoke({"action": action, "details": expense})
        step["result"] = {"status": result["status"]}
    status = result["status"]
    evidence = result.get("evidence")
    finance_note = note if action == "resolve_exception" else previous.get("finance_note")
    run.status, run.routed_to = _DATABASE_STATUS[status]
    run.updated_at = datetime.now(timezone.utc)
    run.draft = {
        "category": expense.title,
        "details": expense.model_dump(mode="json"),
        "expense_status": status,
        "version": previous.get("version", 0) + 1,
        "evidence": evidence.model_dump() if evidence else previous["evidence"],
        "note": note if action in ("request_changes", "decline") else None,
        "finance_note": None if action == "submit" else finance_note,
    }
    db.flush()
    persist_steps(db, run.id, steps)
    log_event(db, run, "expense_action", {
        "action": action, "actor": user.name, "note": note if action != "submit" else None,
        "version": run.draft["version"],
        "submitted_details": run.draft["details"] if action == "submit" else None,
        "policy_evidence": run.draft["evidence"] if action == "submit" else None,
    })
    if status in ("budget_owner", "finance"):
        queue = "Budget owner decision" if status == "budget_owner" else "Finance exception review"
        notify(db, run, f"{queue} needed for {expense.title}.", target_role=run.routed_to,
               type="needs_approval" if status == "budget_owner" else "needs_review")
    else:
        message, kind = {
            "approved": ("was approved.", "approved"),
            "declined": ("was declined.", "rejected"),
            "changes_requested": ("needs changes.", "changes_requested"),
        }[status]
        notify(db, run, f"{expense.title} {message}", user_id=run.user_id, type=kind)
    db.commit()
    return _record(run)
