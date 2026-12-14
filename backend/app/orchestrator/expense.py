"""Policy and command graph for conference and training pre-approvals."""
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.run_trace import trace_step

WORKFLOW = "expense_preapproval"
MONEY_LIMIT = Decimal("3000.00")

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1500)]
Kind = Literal["conference", "training"]
Amount = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2)]
CostCenter = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
Action = Literal["submit", "approve", "request_changes", "decline", "resolve_exception"]
Status = Literal["budget_owner", "finance", "changes_requested", "approved", "declined"]


class ExpenseDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Kind
    title: Title
    amount: Amount
    event_date: date
    cost_center: CostCenter
    justification: Note


class ExpenseCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Action
    version: Annotated[int, Field(strict=True, gt=0)]
    note: Note | None = None
    details: ExpenseDetails | None = None


class PolicyEvidence(BaseModel):
    title: str = "Conference and Training Pre-approval Policy"
    version: str = "1.0"
    section: str
    excerpt: str
    outcome: Literal["standard", "exception"]


def evaluate_policy(amount: Decimal) -> PolicyEvidence:
    if amount > MONEY_LIMIT:
        return PolicyEvidence(
            section="2.2",
            excerpt="Conference and training purchases over $3,000 USD require a documented Finance exception before the budget owner can approve.",
            outcome="exception",
        )
    return PolicyEvidence(
        section="2.1",
        excerpt="Conference and training purchases up to and including $3,000 USD require budget owner approval before booking.",
        outcome="standard",
    )


class ExpenseState(TypedDict, total=False):
    action: Action
    details: ExpenseDetails
    status: Status
    evidence: PolicyEvidence


def review_policy(state: ExpenseState) -> ExpenseState:
    amount = state["details"].amount
    with trace_step("tool", "evaluate_expense_policy", arguments={"amount": str(amount)}) as step:
        evidence = evaluate_policy(amount)
        step["result"] = evidence.model_dump(mode="json")
    return {"evidence": evidence, "status": "finance" if evidence.outcome == "exception" else "budget_owner"}


def record_decision(state: ExpenseState) -> ExpenseState:
    statuses: dict[str, Status] = {
        "approve": "approved",
        "decline": "declined",
        "request_changes": "changes_requested",
        "resolve_exception": "budget_owner",
    }
    return {"status": statuses[state["action"]]}


# The lifecycle survives between commands in the request row. Nodes have no side effects.
builder = StateGraph(ExpenseState)
builder.add_node("review_policy", review_policy)
builder.add_node("record_decision", record_decision)
builder.add_conditional_edges(
    START,
    lambda state: "review_policy" if state["action"] == "submit" else "record_decision",
    {"review_policy": "review_policy", "record_decision": "record_decision"},
)
builder.add_edge("review_policy", END)
builder.add_edge("record_decision", END)
expense_graph = builder.compile()
