import json
from decimal import Decimal
from pathlib import Path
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


    def test_public_walkthrough_matches_the_real_policy_and_status_transitions(self):
        samples_path = Path(__file__).resolve().parents[2] / "frontend/src/content/expense-demo.json"
        samples = json.loads(samples_path.read_text(encoding="utf-8"))
        self.assertEqual([sample["amount"] for sample in samples], ["3000.00", "3000.01", "3000.00"])
        for sample in samples:
            with self.subTest(sample=sample["id"]), tracing_context(enabled=False):
                details = ExpenseDetails.model_validate({
                    **DETAILS, "amount": sample["amount"], "kind": sample["kind"],
                })
                submitted = expense_graph.invoke({"action": "submit", "details": details})
                self.assertEqual(submitted["status"], sample["route"])
                self.assertEqual(submitted["evidence"].model_dump(), sample["evidence"])
                self.assertEqual(sample["history"][0]["action"], "submit")
                for event in sample["history"]:
                    event_details = details if not event.get("amount") else ExpenseDetails.model_validate({
                        **details.model_dump(), "amount": event["amount"],
                    })
                    state = expense_graph.invoke({"action": event["action"], "details": event_details})
                    self.assertEqual(state["status"], event["status"])
