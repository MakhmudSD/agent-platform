from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from google.api_core.exceptions import InternalServerError
from pydantic import BaseModel, StrictBool

from app.core.run_limits import RunBudget, RunStopped
from app.core.run_trace import collect
from app.services import llm
from app.services.mutation_gate import approved_mutation


class Contract(BaseModel):
    ready: StrictBool


class ReliabilityTests(TestCase):
    def setUp(self):
        settings = SimpleNamespace(
            gemini_api_key="fixture", llm_model="primary", llm_fallback_model="secondary",
            provider_timeout_seconds=4, llm_max_output_tokens=64,
            llm_input_price_per_million_usd=1, llm_output_price_per_million_usd=2,
            llm_fallback_input_price_per_million_usd=None, llm_fallback_output_price_per_million_usd=None,
        )
        for mock_patch in (patch.object(llm, "get_settings", return_value=settings),
                           patch.object(llm, "_ensure_configured"), patch("time.sleep")):
            mock_patch.start()
            self.addCleanup(mock_patch.stop)

    def test_validates_and_retries_once_with_error(self):
        model = Mock()
        model.generate_content.side_effect = [SimpleNamespace(text='{"ready":"true"}'),
                                             SimpleNamespace(text='{"ready":true}')]
        steps = []
        with patch.object(llm.genai, "GenerativeModel", return_value=model), collect(steps):
            self.assertEqual(llm.structured_call("Return JSON", "source", contract=Contract), {"ready": True})
        self.assertEqual(model.generate_content.call_count, 2)
        self.assertIn("ready", model.generate_content.call_args.args[0])
        self.assertEqual(model.generate_content.call_args.kwargs["request_options"]["timeout"], 4)
        self.assertEqual([s["error"] for s in steps], ["ValidationError", None])

    def test_retries_transient_and_uses_secondary(self):
        primary = Mock()
        primary.generate_content.side_effect = InternalServerError("fixture")
        secondary = Mock()
        secondary.generate_content.return_value = SimpleNamespace(text='{"ready":true}')
        with patch.object(llm.genai, "GenerativeModel", side_effect=[primary, primary, secondary]):
            self.assertEqual(llm.structured_call("Return JSON", "source", contract=Contract), {"ready": True})
        self.assertEqual(primary.generate_content.call_count, 2)
        self.assertEqual(secondary.generate_content.call_count, 1)

    def test_bad_second_result_stops_and_invalid_mutation_is_never_entered(self):
        model = Mock()
        model.generate_content.return_value = SimpleNamespace(text='{"ready":"true"}')
        with patch.object(llm.genai, "GenerativeModel", return_value=model), self.assertRaises(RunStopped):
            llm.structured_call("Return JSON", "source", contract=Contract)
        self.assertEqual(model.generate_content.call_count, 2)
        for action in ("finalize_request", "delete"):
            with self.assertRaises(RunStopped), approved_mutation(action, "run-1", {}):
                self.fail("A mutation without human approval executed.")

    def test_step_and_token_limits(self):
        budget = RunBudget(max_steps=1, max_tokens=300)
        budget.enter_step()
        with self.assertRaises(RunStopped):
            budget.enter_step()
        with collect([], budget), patch.object(llm.genai, "GenerativeModel") as provider:
            with self.assertRaises(RunStopped):
                llm.structured_call("Return JSON", "x" * 100, contract=Contract)
            provider.assert_not_called()
