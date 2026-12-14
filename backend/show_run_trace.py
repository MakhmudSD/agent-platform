import argparse
import json
from uuid import UUID

from sqlalchemy import select

from app.db.models import RunStep
from app.db.session import SessionLocal


def main():
    parser = argparse.ArgumentParser(description="Read a run's stored trace using trusted database access.")
    parser.add_argument("run_id", type=UUID)
    parser.add_argument("--include-content", action="store_true")
    args = parser.parse_args()
    fields = ["invocation_id", "ordinal", "kind", "name", "started_at", "latency_ns", "usage", "cost_usd", "error"]
    if args.include_content:
        fields.extend(("prompt", "arguments", "result"))
    with SessionLocal() as db:
        rows = db.scalars(select(RunStep).where(RunStep.run_id == str(args.run_id))
                          .order_by(RunStep.started_at, RunStep.ordinal)).all()
    if not rows:
        parser.exit(1, "No stored steps for this run.\n")
    print(json.dumps([{key: getattr(row, key) for key in fields} for row in rows], indent=2, default=str))


if __name__ == "__main__":
    main()
