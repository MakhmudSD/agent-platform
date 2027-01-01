"""
OpenTelemetry setup — operational tracing only (latency, request/graph/node
timing), console exporter, no real backend stood up.

This is deliberately separate from two other tracing-shaped things already
in this codebase, which answer different questions:
- run_events (db/models.py) is the client-facing audit trail — "what
  happened to this request."
- LangSmith (services/llm.py, services/embedding.py) is AI-decision
  tracing — "why did the model decide what it decided, with what prompt."
This module only answers "where did the time go" — plain request/graph/node
latency, the question an ops dashboard would care about. None of the three
replaces either of the others.
"""
from __future__ import annotations

import functools
from typing import Callable

from langgraph.errors import GraphInterrupt
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor
from opentelemetry.trace import Status, StatusCode

from app.core import events
from app.core.run_trace import collect, trace_step

_provider = TracerProvider(resource=Resource.create({"service.name": "agent-platform-backend"}))
# SimpleSpanProcessor exports each span synchronously as it ends, so it
# shows up in the console immediately -- right for "prove this works right
# now," not for production throughput (BatchSpanProcessor would be the
# production choice once/if a real backend gets stood up).
_provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
trace.set_tracer_provider(_provider)

tracer = trace.get_tracer("agent-platform")


def _log_token_usage(node: str, state: dict, config: dict) -> None:
    totals = events.pop_token_usage()
    if not totals["calls"]:
        return
    configurable = (config or {}).get("configurable") or {}
    db, run = configurable.get("db"), configurable.get("run")
    if db is None or run is None:
        return
    from app.orchestrator.audit import log_event

    log_event(db, run, "token_usage", {"node": node, **totals})


def instrument_app(app) -> None:
    """Auto-instruments FastAPI: one span per HTTP request."""
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    FastAPIInstrumentor.instrument_app(app, excluded_urls=r"/(?:visitor-activity|visitor-eligibility)(?:\?|$)")


def traced_node(name: str) -> Callable:
    """Wraps a LangGraph node function in its own span. Spans nest
    automatically via OTel's context propagation: as long as this runs
    while the graph.invoke() span (see graph.py) is still current on the
    same thread -- true for LangGraph's synchronous .invoke() -- each node
    span comes out as a child of it, and graph.invoke as a child of the
    FastAPI request span."""

    def decorator(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(state, config):
            run_id = state.get("run_id", "")
            # record_exception/set_status_on_exception=False: the default
            # auto-handling would run *after* our except block below and
            # clobber the OK status we set for GraphInterrupt back to ERROR.
            # We take over exception recording entirely instead, so real
            # errors still get recorded properly and GraphInterrupt doesn't.
            with tracer.start_as_current_span(
                f"node.{name}", record_exception=False, set_status_on_exception=False,
            ) as span:
                span.set_attribute("graph.node", name)
                span.set_attribute("run.id", run_id)
                events.emit(run_id, {"type": "node_started", "node": name})
                events.set_current(run_id, name)
                try:
                    budget = config["configurable"].get("run_budget")
                    with collect(config["configurable"].get("run_steps"), budget), trace_step("graph", name) as step:
                        if budget:
                            budget.enter_step()
                        result = fn(state, config)
                        step["result"] = {"updated": sorted(result)}
                except GraphInterrupt:
                    # LangGraph's normal pause-for-human-input mechanism,
                    # implemented as a raised exception -- not a real
                    # failure. Must still propagate (LangGraph's own
                    # machinery catches it), just not as an error span. Not
                    # emitting node_finished here on purpose: the node
                    # hasn't finished, it's suspended.
                    span.set_status(Status(StatusCode.OK))
                    raise
                except Exception as exc:
                    span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
                    events.emit(run_id, {"type": "node_failed", "node": name, "error": type(exc).__name__})
                    raise
                else:
                    span.set_status(Status(StatusCode.OK))
                    _log_token_usage(name, state, config)
                    events.emit(run_id, {"type": "node_finished", "node": name})
                    return result
                finally:
                    events.clear_current()

        return wrapper

    return decorator
