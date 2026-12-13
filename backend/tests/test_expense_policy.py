from decimal import Decimal
from unittest import TestCase

from langsmith import tracing_context
from pydantic import ValidationError

from app.orchestrator.expense import ExpenseDetails, evaluate_policy, expense_graph

DETAILS = {
    "kind": "conference", "title": "Platform Summit", "amount": "3000.00",
    "event_date": "2027-02-12", "cost_center": "ENG", "justification": "Staff training",
}


class ExpensePolicyTests(TestCase):
    def test_policy_boundary_has_a_versioned_clause(self):
        for amount, outcome, clause in (
            ("0.01", "standard", "2.1"), ("3000", "standard", "2.1"), ("3000.01", "exception", "2.2"),
        ):
            with self.subTest(amount=amount):
                evidence = evaluate_policy(Decimal(amount))
                self.assertEqual((evidence.outcome, evidence.section, evidence.version), (outcome, clause, "1.0"))

    def test_invalid_amount_and_unrecognized_expense_are_rejected(self):
        for changes in ({"amount": "0"}, {"amount": "3000.001"}, {"amount": "NaN"}, {"kind": "software"}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                ExpenseDetails.model_validate({**DETAILS, **changes})

    def test_graph_hands_standard_and_exception_requests_to_distinct_queues(self):
        for amount, status in (("3000.00", "budget_owner"), ("3000.01", "finance")):
            details = ExpenseDetails.model_validate({**DETAILS, "amount": amount})
            with tracing_context(enabled=False):
                self.assertEqual(expense_graph.invoke({"action": "submit", "details": details})["status"], status)
