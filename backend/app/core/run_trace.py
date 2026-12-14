from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from time import perf_counter_ns
from uuid import uuid4

from app.db.models import RunStep
from app.core.run_limits import active_budget
from langgraph.errors import GraphInterrupt

_active: ContextVar[list | None] = ContextVar("run_steps", default=None)


@contextmanager
def collect(steps, budget=None):
    limit_token = active_budget.set(budget)
    token = _active.set(steps)
    try:
        yield
    finally:
        _active.reset(token)
        active_budget.reset(limit_token)


@contextmanager
def trace_step(kind, name, *, prompt=None, arguments=None):
    steps = _active.get()
    entry = dict(kind=kind, name=name, prompt=prompt, arguments=arguments,
                 result=None, usage=None, cost_usd=None, error=None,
                 started_at=datetime.now(timezone.utc))
    if steps is not None:
        steps.append(entry)
    started = perf_counter_ns()
    try:
        yield entry
    except GraphInterrupt:
        entry["result"] = {"paused": True}
        raise
    except Exception as exc:
        entry["error"] = type(exc).__name__
        raise
    finally:
        entry["latency_ns"] = perf_counter_ns() - started


def persist_steps(db, run_id, steps):
    invocation_id = str(uuid4())
    db.add_all(RunStep(run_id=run_id, invocation_id=invocation_id, ordinal=ordinal, **entry)
               for ordinal, entry in enumerate(steps, start=1))
