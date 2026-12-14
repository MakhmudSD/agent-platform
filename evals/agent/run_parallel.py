"""Evaluate the unmodified checkout's case runner at a fixed concurrency."""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime
from decimal import Decimal
from collections import Counter
import fcntl
import re
from tempfile import TemporaryDirectory
from time import monotonic_ns, sleep
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import subprocess
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

_runner = None


def load_runner(root):
    spec = spec_from_file_location("ax_case_runner", root / "evals/agent/run.py")
    runner = module_from_spec(spec)
    spec.loader.exec_module(runner)
    return runner


_meter = None


def record_usage(response):
    try:
        usage = response.usage_metadata
        prompt = getattr(usage, "prompt_token_count", None)
        total = getattr(usage, "total_token_count", None)
        if total is None or prompt is None or not total:
            raise ValueError("Missing token metadata")
        _meter["input_tokens"] += prompt
        _meter["output_tokens"] += max(0, total - prompt)
        _meter["cached_tokens"] += getattr(usage, "cached_content_token_count", 0) or 0
        _meter["metered_responses"] += 1
    except (AttributeError, ValueError):
        _meter["responses_without_usage"] += 1


class ObservedStream:
    def __init__(self, response):
        self.response = response

    def __iter__(self):
        try:
            yield from self.response
        finally:
            record_usage(self.response)

    def __getattr__(self, name):
        return getattr(self.response, name)


def initialize_worker(root, pace_file, spacing_ns, model_name):
    global _runner
    _runner = load_runner(root)
    if not model_name:
        return
    import google.generativeai as genai

    generate = genai.GenerativeModel.generate_content

    def paced(model, *args, **kwargs):
        if model.model_name.removeprefix("models/") != model_name:
            raise RuntimeError("The benchmark encountered an unpinned generation model.")
        started = monotonic_ns()
        if spacing_ns:
            with pace_file.open("r+") as state:
                fcntl.flock(state, fcntl.LOCK_EX)
                previous = int(state.read() or "0")
                wait = previous + spacing_ns - monotonic_ns()
                if wait > 0:
                    sleep(wait / 1_000_000_000)
                state.seek(0)
                state.write(str(monotonic_ns()))
                state.truncate()
                state.flush()
        _meter["pacing_ns"] += monotonic_ns() - started
        _meter["generation_attempts"] += 1
        try:
            response = generate(model, *args, **kwargs)
        except Exception as exc:
            _meter["provider_errors"][type(exc).__name__] += 1
            raise
        if kwargs.get("stream"):
            return ObservedStream(response)
        record_usage(response)
        return response

    genai.GenerativeModel.generate_content = paced


def execute(case):
    global _meter
    _meter = Counter(provider_errors=Counter())
    result = _runner.run_case(case, "live")
    result["measured_generation"] = dict(_meter)
    result["latency_excluding_pacing_ms"] = max(0, result["latency_ns"] - _meter["pacing_ns"]) / 1_000_000
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--phase", choices=("baseline", "after"), required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--model")
    parser.add_argument("--seconds-between-requests", type=Decimal, default=Decimal(0))
    parser.add_argument("--free-tier", action="store_true", help="Record charge at the verified Google Gemini free-tier price.")
    args = parser.parse_args()
    if args.model and not re.fullmatch(r"gemini-[a-z0-9.-]+", args.model):
        parser.error("Use a concrete Gemini model ID.")
    if not args.seconds_between_requests.is_finite() or args.seconds_between_requests < 0:
        parser.error("Request spacing must be finite and nonnegative.")
    if args.model:
        os.environ["LLM_MODEL"] = args.model
        os.environ["LLM_FALLBACK_MODEL"] = ""

    if args.workers < 1 or args.workers > 8:
        parser.error("--workers must be from 1 to 8.")
    if not os.environ.get("GEMINI_API_KEY"):
        parser.error("Export GEMINI_API_KEY.")
    db = urlsplit(os.environ.get("DATABASE_URL", ""))
    if db.hostname not in ("127.0.0.1", "localhost", "::1") or not db.path.endswith("_eval"):
        parser.error("Use a dedicated localhost PostgreSQL database ending in _eval.")
    os.environ["LANGSMITH_TRACING"] = os.environ["LANGCHAIN_TRACING_V2"] = "false"
    runner = load_runner(args.root)
    runner.setup(False)
    from app.orchestrator import graph
    graph._checkpointer_pool.close()
    cases = json.loads((args.root / "evals/agent/tasks.json").read_text())

    rows_by_id = {}
    with TemporaryDirectory(prefix="ax-eval-pace-") as temp:
        pace_file = Path(temp) / "last-request"
        pace_file.touch()
        options = (args.root, pace_file, int(args.seconds_between_requests * 1_000_000_000), args.model)
        with ProcessPoolExecutor(max_workers=args.workers, initializer=initialize_worker, initargs=options) as pool:
            futures = [pool.submit(execute, case) for case in cases]
            for future in as_completed(futures):
                row = future.result()
                rows_by_id[row["id"]] = row
                print(f"{args.phase} {len(rows_by_id)}/{len(cases)} {row['id']}: {row['status'] or row['error']}", flush=True)
    rows = [rows_by_id[case["id"]] for case in cases]
    costs = [Decimal(row["estimated_cost_usd"]) for row in rows if row["estimated_cost_usd"] is not None]
    acceptance = [check for row in rows for check in row["accepted_schema"]]
    times = [row["latency_ms"] for row in rows]
    metrics = {
        "cases": len(rows), "success": sum(row["success"] for row in rows),
        "tool_match": sum(row["tool_match"] for row in rows),
        "schema_valid": sum(acceptance), "schema_observed": len(acceptance),
        "p50_ms": runner.percentile(times, .50), "p95_ms": runner.percentile(times, .95),
        "costed_runs": len(costs), "mean_estimated_cost_usd": str(sum(costs)/len(costs)) if costs else None,
    }
    if args.model:
        timings = [row["latency_excluding_pacing_ms"] for row in rows]
        totals = Counter()
        failures = Counter()
        for row in rows:
            for key, value in row["measured_generation"].items():
                if key == "provider_errors":
                    failures.update(value)
                else:
                    totals[key] += value
        metrics.update(p50_excluding_pacing_ms=runner.percentile(timings, .50),
                       p95_excluding_pacing_ms=runner.percentile(timings, .95),
                       generation_attempts=totals["generation_attempts"],
                       metered_responses=totals["metered_responses"],
                       responses_without_usage=totals["responses_without_usage"],
                       input_tokens=totals["input_tokens"], output_tokens=totals["output_tokens"],
                       cached_tokens=totals["cached_tokens"], provider_errors=dict(failures))
        from app.core.config import get_settings
        config = get_settings()
        reference = (Decimal(str(config.llm_input_price_per_million_usd)) * totals["input_tokens"]
                     + Decimal(str(config.llm_output_price_per_million_usd)) * totals["output_tokens"]) / Decimal(1_000_000)
        metrics["reference_paid_generation_usd"] = str(reference) if totals["metered_responses"] else None
        metrics["free_tier_generation_usd"] = "0" if args.free_tier and totals["metered_responses"] else None
    commit = subprocess.check_output(["git", "-C", str(args.root), "rev-parse", "--short=12", "HEAD"], text=True).strip()
    date = datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()
    args.output_dir.mkdir(exist_ok=True, parents=True)
    label = f"-{args.model}" if args.model else ""
    path = args.output_dir / f"{date}-{commit}-{args.phase}-live{label}.json"
    result = dict(commit=commit, phase=args.phase, lane="live", workers=args.workers, model=args.model,
                  fallback=False if args.model else None, seconds_between_requests=str(args.seconds_between_requests),
                  free_tier=args.free_tier, metrics=metrics, rows=rows)
    path.write_text(json.dumps(result, indent=2)+"\n")
    path.with_suffix(".md").write_text(
        f"# Live AX {args.phase}\n\n{args.workers} workers. Successful provider usage is priced at configured rates.\n\n"
        + "| Metric | Value |\n| --- | --- |\n"
        + "".join(f"| {key} | {value if value is not None else 'Unavailable'} |\n" for key,value in metrics.items())
    )
    print(json.dumps(metrics, indent=2))
    print(path)


if __name__ == "__main__":
    main()
