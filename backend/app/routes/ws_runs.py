"""
WebSocket channel for live run progress: node start/finish, the audit
trail as it's written, and LLM tokens as they're generated -- all pushed
to the client while a run/resume is in flight, instead of the client
waiting silently for the single REST response.

Cookie clients can use one long-lived connection per browser tab; proxy
clients use a fresh short-lived ticket per action. The client sends one action at
a time ({"action": "start"|"message"|"approval", ...}); the server streams
zero or more progress events for that action, then exactly one terminal
{"type": "result", ...} or {"type": "error", ...} message, mirroring the
same run_id/status/card shape the REST endpoints in routes/runs.py return
-- so a client that only cares about the final state can treat this like
REST-over-a-socket and ignore everything but "result".

The REST endpoints in routes/runs.py are untouched and still work exactly
as before; this is purely additive.
"""
from __future__ import annotations

import asyncio
import logging
import traceback
import uuid
from time import time

from fastapi import APIRouter, Depends, Response, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from app.core import events
from app.core.config import get_settings, is_origin_allowed, parse_allowed_origins
from app.core.deps import can_decide, get_current_user, is_demo_admin
from app.core.security import SESSION_COOKIE_NAME, create_run_socket_ticket, decode_session_token
from app.db.models import Run, User
from app.db.session import SessionLocal
from app.orchestrator import graph

router = APIRouter()
logger = logging.getLogger(__name__)


class _EventPump:
    """Bridges events.emit() calls made on a worker thread (inside a node
    or an LLM call) back onto this connection's asyncio event loop, so they
    can be sent over the WebSocket as they happen."""

    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self.queue: asyncio.Queue = asyncio.Queue()

    def sink(self, event: dict) -> None:
        try:
            asyncio.run_coroutine_threadsafe(self.queue.put(event), self._loop)
        except RuntimeError:
            # Event loop already closed (client disconnected mid-run) --
            # the run itself must still complete and commit; just drop the
            # now-unwatchable progress event instead of raising into the
            # node/LLM call that's trying to emit it.
            pass


async def _pump_events(ws: WebSocket, pump: _EventPump, stop: asyncio.Event) -> None:
    while True:
        get_task = asyncio.create_task(pump.queue.get())
        stop_task = asyncio.create_task(stop.wait())
        done, pending = await asyncio.wait({get_task, stop_task}, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        if get_task in done:
            await ws.send_json(get_task.result())
        if stop_task in done and pump.queue.empty():
            break


async def _run_watched(ws: WebSocket, run_id: str, fn, *args):
    """Registers a live sink for a known run_id, runs the blocking graph
    call off the event loop, streams every event emitted during it, then
    returns the call's result once streaming has caught up."""
    loop = asyncio.get_running_loop()
    pump = _EventPump(loop)
    stop = asyncio.Event()

    events.register(run_id, pump.sink)
    pump_task = asyncio.create_task(_pump_events(ws, pump, stop))
    try:
        result = await run_in_threadpool(fn, *args)
    finally:
        events.unregister(run_id)
        stop.set()
        await pump_task
    return result


async def _start_watched(ws: WebSocket, db, requester_name: str, message: str, user_id: str):
    """Same as _run_watched, but for start_run specifically: run.id doesn't
    exist until start_run has flushed it, so the sink is registered from
    inside the on_run_created callback (called on the worker thread, the
    instant run.id is known) rather than before the call."""
    loop = asyncio.get_running_loop()
    pump = _EventPump(loop)
    stop = asyncio.Event()
    registered_run_id: dict[str, str] = {}

    def on_run_created(run: Run) -> None:
        registered_run_id["id"] = run.id
        events.register(run.id, pump.sink)

    pump_task = asyncio.create_task(_pump_events(ws, pump, stop))
    try:
        result = await run_in_threadpool(
            graph.start_run, db, requester_name, message, on_run_created, user_id,
        )
    finally:
        if registered_run_id.get("id"):
            events.unregister(registered_run_id["id"])
        stop.set()
        await pump_task
    return result


@router.post("/ws/runs/ticket")
def issue_run_socket_ticket(response: Response, user: User = Depends(get_current_user)):
    response.headers["Cache-Control"] = "no-store"
    return {"ticket": create_run_socket_ticket(user.id)}


def _authenticate(ws: WebSocket, db) -> tuple[str, int] | None:
    """Same trust source as the REST routes (core.deps.get_current_user):
    the session cookie (or a purpose-bound socket ticket), decoded with the
    same secret. FastAPI's Depends()
    injection doesn't run for WebSocket handshakes, so this duplicates the
    decode step rather than reusing the dependency directly."""
    protocols = ws.scope.get("subprotocols", [])
    if len(protocols) == 2 and protocols[0] == "ax-run":
        payload = decode_session_token(protocols[1], purpose="run_socket")
    else:
        token = ws.cookies.get(SESSION_COOKIE_NAME)
        payload = decode_session_token(token) if token else None
    if payload is None:
        return None
    user = db.get(User, payload["sub"])
    if user is None or is_demo_admin(user):
        return None
    # Retain only immutable signed claims, never a session-bound ORM instance.
    return user.id, int(payload["exp"])


def _owner_or_admin(run: Run, user: User) -> bool:
    # Same rule as routes/runs.py's _require_owner_or_admin: an ownerless run
    # (owner deleted) is NOT open to everyone, only to admin.
    if user.role.value == "admin":
        return True
    return run.user_id is not None and run.user_id == user.id


@router.websocket("/ws/runs")
async def runs_ws(ws: WebSocket) -> None:
    # Before accept(): an untrusted page must not get an open socket that
    # carries the victim's cookie. Closing here makes the handshake fail (403).
    if not is_origin_allowed(ws.headers.get("origin"), parse_allowed_origins(get_settings().allowed_origins)):
        logger.warning("Rejected WebSocket handshake from an origin not in ALLOWED_ORIGINS")
        await ws.close(code=1008)
        return
    auth_db = SessionLocal()
    try:
        identity = _authenticate(ws, auth_db)
    finally:
        auth_db.close()
    if identity is None:
        await ws.close(code=1008)
        return
    user_id, expires_at = identity
    await ws.accept(subprotocol="ax-run" if "ax-run" in ws.scope.get("subprotocols", []) else None)

    try:
        while True:
            body = await ws.receive_json()
            # An action admitted before expiry may finish; subsequent actions
            # must establish a new authenticated connection.
            if time() >= expires_at:
                await ws.close(code=1008)
                return
            action = body.get("action")
            db = SessionLocal()
            try:
                # A long-lived socket must not keep a deleted account or stale
                # authorization role alive after the initial handshake.
                user = db.get(User, user_id)
                if user is None or is_demo_admin(user) or time() >= expires_at:
                    await ws.close(code=1008)
                    return
                if action == "start":
                    if user.role.value not in ("requester", "admin"):
                        await ws.send_json({"type": "error", "detail": "Requires role: requester or admin"})
                        continue
                    run, card = await _start_watched(ws, db, user.name, body["message"], user.id)
                    await ws.send_json({"type": "result", "run_id": run.id, "status": run.status, "card": card.model_dump()})

                elif action == "message":
                    run_id = body["run_id"]
                    run = db.get(Run, run_id)
                    if run is None:
                        await ws.send_json({"type": "error", "detail": "Run not found"})
                        continue
                    if not _owner_or_admin(run, user):
                        await ws.send_json({"type": "error", "detail": "Not your request"})
                        continue
                    card = await _run_watched(ws, run_id, graph.handle_message, db, run, body["message"])
                    await ws.send_json({"type": "result", "run_id": run.id, "status": run.status, "card": card.model_dump()})

                elif action == "field_patch":
                    # A requester overwriting or pre-filling one field on
                    # their own in-progress draft (see AgentVisuals.tsx's
                    # editable field chips) -- same ownership rule as
                    # "message" since it's still their draft being edited,
                    # just a structured value instead of free text.
                    run_id = body["run_id"]
                    run = db.get(Run, run_id)
                    if run is None:
                        await ws.send_json({"type": "error", "detail": "Run not found"})
                        continue
                    if not _owner_or_admin(run, user):
                        await ws.send_json({"type": "error", "detail": "Not your request"})
                        continue
                    card = await _run_watched(
                        ws, run_id, graph.handle_field_patch, db, run, body["field"], body["value"],
                    )
                    await ws.send_json({"type": "result", "run_id": run.id, "status": run.status, "card": card.model_dump()})

                elif action == "approval":
                    if user.role.value not in ("approver", "reviewer", "admin"):
                        await ws.send_json({"type": "error", "detail": "Requires role: approver, reviewer, or admin"})
                        continue
                    run_id = body["run_id"]
                    run = db.get(Run, run_id)
                    if run is None:
                        await ws.send_json({"type": "error", "detail": "Run not found"})
                        continue
                    if not can_decide(run, user):
                        await ws.send_json({"type": "error", "detail": "This request wasn't routed to you"})
                        continue
                    card = await _run_watched(
                        ws, run_id, graph.handle_approval_response, db, run, body["approved"], body.get("reason"),
                        user.name,
                    )
                    await ws.send_json({"type": "result", "run_id": run.id, "status": run.status, "card": card.model_dump()})

                else:
                    await ws.send_json({"type": "error", "detail": f"Unknown action {action!r}"})
            except Exception as exc:
                # Client gets a generic message plus a reference; the server
                # log gets the exception type and traceback frames only --
                # exception text can carry SQL parameters or user message
                # content, so it is deliberately not logged or returned.
                ref = uuid.uuid4().hex[:8]
                logger.error(
                    "ws_runs action failed ref=%s action=%s user_id=%s exc_type=%s\n%s",
                    ref, action, user_id, type(exc).__name__, "".join(traceback.format_tb(exc.__traceback__)),
                )
                await ws.send_json({"type": "error", "detail": f"Something went wrong. Please try again. (ref {ref})"})
            finally:
                db.close()
    except WebSocketDisconnect:
        pass
