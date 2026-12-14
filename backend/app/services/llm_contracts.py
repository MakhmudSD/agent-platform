from typing import Literal

from pydantic import BaseModel, ConfigDict, FiniteFloat, StrictBool


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DraftFields(Contract):
    category: str | None = None
    amount: FiniteFloat | None = None
    date: str | None = None
    justification: str | None = None
    cost_center: str | None = None
    urgent: StrictBool | None = None
    requester: str | None = None


class IntakeResult(Contract):
    updated_draft: DraftFields
    ready_to_draft: StrictBool
    next_question: str | None = None
    topic_switch: StrictBool = False
    topic_switch_summary: str | None = None


class ManagerResult(Contract):
    next: Literal["intake", "policy_research", "draft"]
    reasoning: str


class TopicSwitchResult(Contract):
    choice: Literal["start_new", "continue_current", "unclear"]


class RelevanceResult(Contract):
    relevant: StrictBool
    refined_query: str | None = None


class PolicyFinding(Contract):
    rule: str
    status: Literal["passed", "binding", "outstanding"]
    evidence: str
    cap: FiniteFloat | None = None


class DraftResult(Contract):
    final_draft: DraftFields
    policy_evaluation: list[PolicyFinding]
    policy_notes: str | None = None


class RoutingResult(Contract):
    routed_to: Literal["approver", "reviewer"]
    reason: str
    confidence: Literal["high", "medium", "low"]
    reviewer_category: Literal["finance", "legal", "it"] | None = None
    triggered_rule: str | None = None


class SummaryResult(Contract):
    summary: str
