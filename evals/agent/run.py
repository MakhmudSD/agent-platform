"""Run the same AX graph and checks on a fixture transport or the configured live provider."""
import argparse
from contextlib import ExitStack
from datetime import datetime
from decimal import Decimal
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
from time import perf_counter_ns
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def percentile(values, p):
    return sorted(values)[math.ceil(len(values) * p) - 1]


def vector(text):
    values = [0.0] * 1536
    for word in re.findall(r"\w+", text.lower()):
        index = int.from_bytes(hashlib.sha256(word.encode()).digest()[:2], "big") % len(values)
        values[index] += 1
    return values


def fixture(case, model_name, system, primary, counters):
    from google.api_core.exceptions import ResourceExhausted, ServiceUnavailable
    from app.orchestrator import nodes as n

    counters[system] = counters.get(system, 0) + 1
    attempt = counters[system]
    fault = case["fault"]
    if system == n.GATHER_SYSTEM_PROMPT:
        if fault == "rate_limit" and attempt == 1:
            raise ResourceExhausted("fixture")
        if fault == "unavailable" and model_name.removeprefix("models/") == primary:
            raise ServiceUnavailable("fixture")
        if fault == "bad_json" and attempt == 1:
            return "{not JSON"
        if fault == "bad_intake" and attempt == 1:
            return {"updated_draft": [], "ready_to_draft": "yes"}
        draft = case["fixture_draft"]
        return {"updated_draft": draft, "ready_to_draft": len(draft) == 5,
                "next_question": "Please supply the missing detail."}
    if system == n.MANAGER_SYSTEM_PROMPT:
        return {"next": "policy_research" if attempt == 1 else "draft", "reasoning": "Check company policy."}
    if system == n.RELEVANCE_SYSTEM_PROMPT:
        return {"relevant": "false" if fault == "bad_relevance" and attempt == 1 else True}
    if system == n.DRAFT_SYSTEM_PROMPT:
        return {"final_draft": case["fixture_draft"], "policy_evaluation": [], "policy_notes": ""}
    if system == n.ESCALATION_SYSTEM_PROMPT:
        return {"routed_to": "invented" if fault == "bad_route" and attempt == 1 else "approver",
                "reason": "Standard review.", "confidence": "high"}
    if system == n.APPROVAL_SUMMARY_SYSTEM_PROMPT:
        return {"summary": "Review the submitted request."}
    raise AssertionError("Unexpected system prompt in fixture")


def schema_valid(system, payload):
    from app.orchestrator import nodes as n
    if not isinstance(payload, dict):
        return False
    checks = {
        n.GATHER_SYSTEM_PROMPT: lambda: isinstance(payload.get("updated_draft"), dict)
        and type(payload.get("ready_to_draft")) is bool,
        n.MANAGER_SYSTEM_PROMPT: lambda: payload.get("next") in ("intake", "policy_research", "draft")
        and isinstance(payload.get("reasoning"), str),
        n.RELEVANCE_SYSTEM_PROMPT: lambda: type(payload.get("relevant")) is bool,
        n.DRAFT_SYSTEM_PROMPT: lambda: isinstance(payload.get("final_draft"), dict)
        and isinstance(payload.get("policy_evaluation"), list),
        n.ESCALATION_SYSTEM_PROMPT: lambda: payload.get("routed_to") in ("approver", "reviewer")
        and payload.get("confidence") in ("high", "medium", "low") and isinstance(payload.get("reason"), str),
        n.APPROVAL_SUMMARY_SYSTEM_PROMPT: lambda: isinstance(payload.get("summary"), str),
    }
    return checks[system]()


class FixtureResponse:
    def __init__(self, value):
        self.text = value if isinstance(value, str) else json.dumps(value)
        self.usage_metadata = SimpleNamespace(prompt_token_count=100, candidates_token_count=20,
                                              total_token_count=120, cached_content_token_count=0)

    def __iter__(self):
        yield self


def install_fixture(case, observed, primary):
    class Model:
        def __init__(self, model_name, system_instruction):
            self.model_name = model_name
            self.system = system_instruction

        def generate_content(self, content, **kwargs):
            value = fixture(case, self.model_name, self.system, primary, observed["attempts"])
            observed["raw"].append(schema_valid(self.system, value))
            return FixtureResponse(value)

    return Model


def setup(fixtures):
    from sqlalchemy import text
    from app.db.models import Base, PolicyDoc
    from app.db.session import engine, SessionLocal
    from app.data.policy_docs.seed_docs import DOCS
    from app.data.seed import migrate_run_stopped_status
    from app.services.embedding import embed_text

    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(engine)
    migrate_run_stopped_status()
    with SessionLocal() as db:
        if db.query(PolicyDoc).count() == 0:
            embed = vector if fixtures else embed_text
            db.add_all(PolicyDoc(title=doc["title"], content=doc["content"],
                                 embedding=embed(doc["content"])) for doc in DOCS)
            db.commit()


def run_case(case, lane):
    from sqlalchemy import select
    from app.core.config import get_settings
    from app.db.models import RunStep
    from app.db.session import SessionLocal
    from app.orchestrator import graph, nodes
    from app.services import llm

    observed = {"attempts": {}, "raw": [], "accepted": []}
    original = llm.structured_call

    def measured(system, content, *args, **kwargs):
        try:
            value = original(system, content, *args, **kwargs)
        except (ValueError, TypeError):
            observed["accepted"].append(False)
            raise
        observed["accepted"].append(schema_valid(system, value))
        return value

    started = perf_counter_ns()
    state, error, draft, steps = None, None, {}, []
    with SessionLocal() as db, ExitStack() as stack:
        stack.enter_context(patch.object(nodes, "structured_call", measured))
        if lane == "fixture":
            stack.enter_context(patch.object(llm.genai, "GenerativeModel",
                                           install_fixture(case, observed, get_settings().llm_model)))
            stack.enter_context(patch("app.services.retrieval.embed_text", vector))
        try:
            run, card = graph.start_run(db, "Synthetic employee", case["message"])
            decision = case["human_decision"]
            if decision in ("approve", "reject") and run.status.value == "awaiting_approval":
                graph.handle_approval_response(db, run, decision == "approve", "Synthetic decision", "Budget owner")
            state, draft = run.status.value, run.draft
            steps = list(db.scalars(select(RunStep).where(RunStep.run_id == run.id)
                                    .order_by(RunStep.started_at, RunStep.ordinal)))
        except Exception as exc:
            error = type(exc).__name__
    elapsed = perf_counter_ns() - started
    wanted = case["expected"]
    tools = [{"name": step.name, "top_k": (step.arguments or {}).get("top_k")} for step in steps if step.kind == "tool"]
    fields_match = all(draft.get(k) == v for k, v in wanted["fields"].items())
    latency = elapsed / 1_000_000
    settings = get_settings()
    usage = [step.usage for step in steps if step.kind == "llm" and step.usage]
    cost = sum((Decimal(item["prompt_token_count"]) * Decimal(str(settings.llm_input_price_per_million_usd))
                + Decimal(max(item["total_token_count"] - item["prompt_token_count"], item["candidates_token_count"]))
                * Decimal(str(settings.llm_output_price_per_million_usd))) / Decimal(1_000_000) for item in usage)
    return dict(id=case["id"], status=state, error=error, success=state == wanted["status"] and fields_match,
                actual_tools=tools, tool_match=error is None and tools == wanted["tools"],
                accepted_schema=observed["accepted"], raw_fixture_schema=observed["raw"],
                latency_ns=elapsed, latency_ms=latency,
                estimated_cost_usd=str(cost) if lane == "live" and usage and error is None else None)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--lane", choices=("fixture", "live"), required=True)
    parser.add_argument("--phase", choices=("baseline", "after"), required=True)
    args = parser.parse_args()
    db_url = os.environ.get("DATABASE_URL", "")
    if urlsplit(db_url).hostname not in ("localhost", "127.0.0.1", "::1") or not urlsplit(db_url).path.endswith("_eval"):
        parser.error("DATABASE_URL must point to a dedicated localhost database ending in _eval")
    if args.lane == "live" and not os.environ.get("GEMINI_API_KEY"):
        parser.error("GEMINI_API_KEY must be exported for the live lane")
    os.environ["LANGSMITH_TRACING"] = os.environ["LANGCHAIN_TRACING_V2"] = "false"
    setup(args.lane == "fixture")
    items = json.loads((ROOT / "evals/agent/tasks.json").read_text())
    rows = [run_case(case, args.lane) for case in items]
    checks = [valid for row in rows for valid in row["accepted_schema"]]
    prices = [Decimal(row["estimated_cost_usd"]) for row in rows if row["estimated_cost_usd"] is not None]
    times = [row["latency_ms"] for row in rows]
    metrics = dict(cases=len(rows), success=sum(row["success"] for row in rows),
                   tool_match=sum(row["tool_match"] for row in rows), schema_valid=sum(checks),
                   schema_observed=len(checks), p50_ms=percentile(times, .50), p95_ms=percentile(times, .95),
                   costed_runs=len(prices), mean_estimated_cost_usd=str(sum(prices) / len(prices)) if prices else None)
    commit = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "--short=12", "HEAD"], text=True).strip()
    date = datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()
    target = ROOT / "evals/results" / f"{date}-{commit}-{args.phase}-{args.lane}.json"
    target.write_text(json.dumps(dict(commit=commit, phase=args.phase, lane=args.lane, metrics=metrics, rows=rows), indent=2) + "\n")
    target.with_suffix(".md").write_text(
        f"# AX {args.phase}, {args.lane}\n\n| Metric | Value |\n| --- | --- |\n"
        + "".join(f"| {key} | {value if value is not None else 'Unavailable'} |\n" for key, value in metrics.items())
    )
    graph = sys.modules.get("app.orchestrator.graph")
    if graph:
        graph._checkpointer_pool.close()
    print(target)
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
