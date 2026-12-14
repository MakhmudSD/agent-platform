"""Gemini transport, structured output validation, and one repair attempt."""
from decimal import Decimal
import json

import google.generativeai as genai
from google.api_core.exceptions import GoogleAPIError
from pydantic import BaseModel, ValidationError

from app.core import events
from app.core.config import get_settings
from app.core.run_limits import RunStopped, active_budget
from app.core.run_trace import trace_step
from app.services.provider_retry import TRANSIENT, retry_transient

_configured = False


def _ensure_configured():
    global _configured
    if not _configured:
        genai.configure(api_key=get_settings().gemini_api_key)
        _configured = True


def _usage(step, response, model, reservation):
    usage = getattr(response, "usage_metadata", None)
    budget = active_budget.get()
    if usage is None:
        if budget:
            budget.record_tokens(reservation)
            step["usage"] = {"budget_tokens": reservation, "unreported": True}
        return
    prompt = getattr(usage, "prompt_token_count", 0) or 0
    output = getattr(usage, "candidates_token_count", 0) or 0
    total = getattr(usage, "total_token_count", 0) or prompt + output
    cached = getattr(usage, "cached_content_token_count", 0) or 0
    step["usage"] = dict(prompt_token_count=prompt, candidates_token_count=output,
                         total_token_count=total, cached_content_token_count=cached)
    if budget:
        budget.record_tokens(total)
        if budget.tokens > budget.max_tokens:
            raise RunStopped("This run reached its model token budget.")
    settings = get_settings()
    if model == settings.llm_model:
        rates = settings.llm_input_price_per_million_usd, settings.llm_output_price_per_million_usd
    else:
        rates = settings.llm_fallback_input_price_per_million_usd, settings.llm_fallback_output_price_per_million_usd
    if None not in rates:
        step["cost_usd"] = (Decimal(prompt) * Decimal(str(rates[0]))
                            + Decimal(max(total-prompt, output)) * Decimal(str(rates[1]))) / Decimal(1_000_000)
    events.add_token_usage(prompt, output, cached, total)


def _attempt(model_name, system, content, contract, response_schema):
    settings = get_settings()
    with trace_step("llm", model_name, prompt=system, arguments={"input": content}) as step:
        budget = active_budget.get()
        allowance = settings.llm_max_output_tokens
        bound = 0
        if budget:
            # Reserve conservatively for the prompt and provider framing before generation.
            bound = len((system + content + json.dumps(response_schema or {})).encode()) + 256
            allowance = budget.output_allowance(bound, allowance)
        model = genai.GenerativeModel(model_name=model_name, system_instruction=system)
        response = model.generate_content(content, generation_config=genai.GenerationConfig(
            temperature=0.2, max_output_tokens=allowance, response_mime_type="application/json",
            response_schema=response_schema,
        ), request_options={"timeout": settings.provider_timeout_seconds, "retry": None})
        _usage(step, response, model_name, bound + allowance)
        step["result"] = {"provider_text": response.text}
        parsed = contract.model_validate_json(response.text)
        step["result"] = parsed.model_dump(mode="json", exclude_none=True, exclude_unset=True)
        return step["result"]


def structured_call(system_prompt: str, user_content: str, response_schema: dict | None = None,
                    *, contract: type[BaseModel]) -> dict:
    settings = get_settings()
    _ensure_configured()
    model = settings.llm_model

    def request(content):
        nonlocal model

        def attempt():
            return _attempt(model, system_prompt, content, contract, response_schema)

        try:
            return retry_transient(attempt)
        except TRANSIENT:
            if not settings.llm_fallback_model or model == settings.llm_fallback_model:
                raise
            model = settings.llm_fallback_model
            return retry_transient(attempt)

    try:
        try:
            return request(user_content)
        except ValidationError as exc:
            errors = [".".join(map(str, issue["loc"])) + ": " + issue["msg"] for issue in exc.errors()]
            repair = "\n\nThe earlier JSON failed validation. Correct these errors and return the full JSON object: "
            return request(user_content + repair + "; ".join(errors)[:1200])
    except ValidationError:
        raise RunStopped("The model could not return a valid structured response.") from None
    except (*TRANSIENT, GoogleAPIError):
        raise RunStopped("The model provider was unavailable or rejected the request.") from None
