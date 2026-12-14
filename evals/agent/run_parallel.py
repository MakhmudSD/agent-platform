"""Evaluate the unmodified checkout's case runner at a fixed concurrency."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from decimal import Decimal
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


def initialize_worker(root):
    global _runner
    _runner = load_runner(root)


def execute(case):
    return _runner.run_case(case, "live")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--phase", choices=("baseline", "after"), required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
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

    with ProcessPoolExecutor(max_workers=args.workers, initializer=initialize_worker, initargs=(args.root,)) as pool:
        rows = list(pool.map(execute, cases))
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
    commit = subprocess.check_output(["git", "-C", str(args.root), "rev-parse", "--short=12", "HEAD"], text=True).strip()
    date = datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()
    args.output_dir.mkdir(exist_ok=True, parents=True)
    path = args.output_dir / f"{date}-{commit}-{args.phase}-live.json"
    result = dict(commit=commit, phase=args.phase, lane="live", workers=args.workers, metrics=metrics, rows=rows)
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
