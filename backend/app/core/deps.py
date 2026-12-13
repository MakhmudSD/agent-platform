"""
FastAPI dependencies for authenticated REST routes. WebSocket auth is
separate (routes/ws_runs.py reads the same cookie directly at connect time
-- FastAPI's dependency injection doesn't apply to the WS handshake the
way it does to HTTP routes) but decodes the same token via
core.security.decode_session_token, so both paths trust one source.
"""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from sqlalchemy import and_, or_, true
from sqlalchemy.orm import Session

from app.core.config import DEMO_EMAIL_SUFFIX
from app.core.security import SESSION_COOKIE_NAME, decode_session_token
from app.db.models import Run, RunStatus, User
from app.db.session import get_db


def is_demo_admin(user: User) -> bool:
    """Public demo credentials must never carry admin rights, whatever role
    the row has in the database. Enforced at login, on every REST request and
    on the WebSocket handshake, so already-issued sessions stop working too."""
    return user.role.value == "admin" and user.email.lower().endswith(DEMO_EMAIL_SUFFIX)


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    payload = decode_session_token(token)
    if payload is None:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    user = db.get(User, payload["sub"])
    if user is None:
        raise HTTPException(status_code=401, detail="User no longer exists")
    if is_demo_admin(user):
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    return user


def require_role(*roles: str):
    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role.value not in roles:
            raise HTTPException(status_code=403, detail=f"Requires role: {' or '.join(roles)}")
        return user

    return dependency


def can_decide(run, user: User) -> bool:
    """Whether `user` is allowed to approve/reject this specific run --
    not just "is an approver/reviewer" in general. A run's routed_to
    (set by escalation_routing_node) picks exactly one decider role;
    admin can always act, matching the rest of this app's admin-bypasses-
    ownership pattern (see routes/runs.py's _require_owner_or_admin)."""
    if user.role.value == "admin":
        return True
    routed_to = run.routed_to or "approver"  # legacy/pre-routing rows default to approver
    return user.role.value == routed_to


# Run visibility policy (the single source for GET /runs, GET /runs/{id} and
# every participant check). Two forms of the same rule, kept in lockstep by
# tests/test_run_authorization.py:
#   admin           every run (README: "all requests across every account")
#   owner           their own runs, whatever their current role
#   approver /      only runs routed to their role (the open queue, see
#   reviewer        Notification docstring) that have been submitted for a
#                   decision or decided -- never another user's in-progress
#                   (gathering/drafting) conversation. routed_to NULL means
#                   "approver", same as can_decide.
# Ownerless runs (owner deleted) are therefore admin-only, except for
# deciders when routed.
DECIDER_VISIBLE_STATUSES = (RunStatus.AWAITING_APPROVAL, RunStatus.FINALIZED, RunStatus.REJECTED)


def can_view_run(run: Run, user: User) -> bool:
    role = user.role.value
    if role == "admin":
        return True
    if run.user_id is not None and run.user_id == user.id:
        return True
    if role in ("approver", "reviewer") and run.status in DECIDER_VISIBLE_STATUSES:
        return can_decide(run, user)
    return False


def visible_runs_clause(user: User):
    """SQL form of can_view_run, for list queries."""
    role = user.role.value
    if role == "admin":
        return true()
    owned = Run.user_id == user.id
    if role == "approver":
        routed = or_(Run.routed_to == "approver", Run.routed_to.is_(None))
    elif role == "reviewer":
        routed = Run.routed_to == "reviewer"
    else:
        return owned
    return or_(owned, and_(Run.status.in_(DECIDER_VISIBLE_STATUSES), routed))
