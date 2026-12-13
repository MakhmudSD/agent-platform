"""
Run visibility/authorization regression tests. No database: runs live in an
in-memory fake whose filter() evaluates the real SQL clause (visible_runs_clause)
against the Run objects, so the list endpoint is exercised end to end.

Policy under test (see app/core/deps.py):
  admin -> every run; owner -> own runs; approver/reviewer -> only runs routed
  to their role that were submitted for decision or decided (never another
  user's in-progress conversation); everyone else -> nothing.

Run from backend/:
    venv/bin/python -m unittest discover -s tests -t . -v
"""
import itertools
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

os.environ["JWT_SECRET_KEY"] = "t" * 48
os.environ["DATABASE_URL"] = "postgresql://invalid:invalid@127.0.0.1:1/none"

from fastapi import FastAPI, HTTPException, Request  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm.evaluator import _EvaluatorCompiler  # noqa: E402  (private API, tests only)

from app.core import deps, security  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.db.models import Run, RunEvent, RunStatus, User, UserRole  # noqa: E402
from app.db.session import get_db  # noqa: E402

# routes import app.orchestrator.graph, which opens a DB pool at import time.
with mock.patch.dict(sys.modules, {"app.orchestrator.graph": mock.MagicMock()}):
    from app.routes import runs as runs_routes  # noqa: E402
    from app.routes import ws_runs  # noqa: E402

SENTINEL = "SENTINEL-PRIVATE-TRANSCRIPT"
NOW = datetime(2026, 10, 22, tzinfo=timezone.utc)


def make_user(user_id: str, role: str) -> SimpleNamespace:
    return SimpleNamespace(
        id=user_id, name=user_id.upper(), email=f"{user_id}@example.com", role=SimpleNamespace(value=role)
    )


REQUESTER = make_user("req1", "requester")
OTHER_REQUESTER = make_user("req2", "requester")
APPROVER = make_user("app1", "approver")
REVIEWER = make_user("rev1", "reviewer")
ADMIN = make_user("adm1", "admin")
ALL_USERS = [REQUESTER, OTHER_REQUESTER, APPROVER, REVIEWER, ADMIN]


def make_run(run_id, owner, status, routed_to, minutes=0, with_event=True) -> Run:
    run = Run(
        id=run_id, user_id=owner, status=status, routed_to=routed_to, requester_name="N/A",
        workflow_type="employee_request", draft={"category": "travel"}, archived=False, folder_id=None,
        created_at=NOW + timedelta(minutes=minutes), updated_at=NOW + timedelta(minutes=minutes),
    )
    if with_event:
        run.events = [RunEvent(
            id=f"e-{run_id}", run_id=run_id, event_type="user_message",
            payload={"text": f"{SENTINEL}-{run_id}"}, created_at=NOW,
        )]
    return run


class FakeQuery:
    def __init__(self, db, model):
        self.db, self.model, self.predicate, self.max = db, model, None, None

    def filter(self, *clauses):
        if self.model is Run:
            (clause,) = clauses
            self.predicate = _EvaluatorCompiler(Run).process(clause)
        return self

    def order_by(self, *_):
        return self

    def limit(self, n):
        self.max = n
        return self

    def first(self):
        return None  # e.g. no existing RunFeedback row

    def all(self):
        rows = [r for r in self.db.runs.values() if self.predicate is None or self.predicate(r)]
        rows.sort(key=lambda r: r.created_at, reverse=True)
        return rows[: self.max]


class FakeDB:
    def __init__(self, runs):
        self.runs = {r.id: r for r in runs}

    def get(self, model, key):
        return self.runs.get(key) if model is Run else None

    def query(self, model):
        return FakeQuery(self, model)

    def add(self, *_):
        pass

    def commit(self):
        pass


# ---------------------------------------------------------------- predicate
class VisibilityPolicyTests(unittest.TestCase):
    def check(self, user, run, expected):
        self.assertEqual(deps.can_view_run(run, user), expected, f"{user.id} -> {run.id}")

    def test_owner_sees_own_run_in_any_status(self):
        for status in RunStatus:
            self.check(REQUESTER, make_run("r", REQUESTER.id, status, None), True)

    def test_requester_never_sees_other_users_runs(self):
        for status, routed in itertools.product(RunStatus, (None, "approver", "reviewer")):
            self.check(REQUESTER, make_run("r", OTHER_REQUESTER.id, status, routed), False)

    def test_deciders_see_only_their_routed_queue_after_submission(self):
        awaiting = RunStatus.AWAITING_APPROVAL
        self.check(APPROVER, make_run("r", "req2", awaiting, "approver"), True)
        self.check(APPROVER, make_run("r", "req2", awaiting, None), True)  # legacy rows default to approver
        self.check(APPROVER, make_run("r", "req2", RunStatus.FINALIZED, "approver"), True)
        self.check(APPROVER, make_run("r", "req2", RunStatus.REJECTED, "approver"), True)
        self.check(APPROVER, make_run("r", "req2", awaiting, "reviewer"), False)
        self.check(REVIEWER, make_run("r", "req2", awaiting, "reviewer"), True)
        self.check(REVIEWER, make_run("r", "req2", awaiting, "approver"), False)
        self.check(REVIEWER, make_run("r", "req2", awaiting, None), False)

    def test_deciders_never_see_in_progress_conversations(self):
        for status in (RunStatus.GATHERING, RunStatus.RETRIEVING, RunStatus.DRAFTING):
            for user, routed in ((APPROVER, "approver"), (APPROVER, None), (REVIEWER, "reviewer")):
                self.check(user, make_run("r", "req2", status, routed), False)

    def test_admin_sees_everything_including_ownerless(self):
        for status, owner in itertools.product(RunStatus, ("req2", None)):
            self.check(ADMIN, make_run("r", owner, status, None), True)

    def test_ownerless_run_is_hidden_from_requesters(self):
        self.check(REQUESTER, make_run("r", None, RunStatus.FINALIZED, "approver"), False)

    def test_sql_clause_matches_python_predicate_for_every_combination(self):
        # Evaluates the real SQL filter in Python so the two forms cannot drift.
        for user in ALL_USERS:
            predicate = _EvaluatorCompiler(Run).process(deps.visible_runs_clause(user))
            for owner, status, routed in itertools.product(
                ("req1", "req2", None), RunStatus, (None, "approver", "reviewer")
            ):
                run = make_run("r", owner, status, routed, with_event=False)
                self.assertEqual(
                    bool(predicate(run)), deps.can_view_run(run, user),
                    f"drift: user={user.id} owner={owner} status={status.value} routed={routed}",
                )


# ------------------------------------------------------------------ routes
class RunEndpointTests(unittest.TestCase):
    def setUp(self):
        self.runs = [
            make_run("own-gathering", "req1", RunStatus.GATHERING, None, 1),
            make_run("own-awaiting", "req1", RunStatus.AWAITING_APPROVAL, "approver", 2),
            make_run("other-gathering", "req2", RunStatus.GATHERING, None, 3),
            make_run("other-awaiting-approver", "req2", RunStatus.AWAITING_APPROVAL, "approver", 4),
            make_run("other-awaiting-legacy", "req2", RunStatus.AWAITING_APPROVAL, None, 5),
            make_run("other-awaiting-reviewer", "req2", RunStatus.AWAITING_APPROVAL, "reviewer", 6),
            make_run("other-finalized-approver", "req2", RunStatus.FINALIZED, "approver", 7),
            make_run("ownerless-finalized", None, RunStatus.FINALIZED, "reviewer", 8),
        ]
        app = FastAPI()
        app.include_router(runs_routes.router)

        def fake_current_user(request: Request):
            who = request.headers.get("x-test-user")
            if who is None:
                raise HTTPException(status_code=401, detail="Not authenticated")
            return next(u for u in ALL_USERS if u.id == who)

        app.dependency_overrides[deps.get_current_user] = fake_current_user
        app.dependency_overrides[get_db] = lambda: FakeDB(self.runs)
        self.client = TestClient(app)

    def as_user(self, user):
        return {"x-test-user": user.id}

    def listed(self, user):
        res = self.client.get("/runs", headers=self.as_user(user))
        self.assertEqual(res.status_code, 200)
        return {r["run_id"] for r in res.json()}

    # --- list ---
    def test_unauthenticated_is_rejected(self):
        self.assertEqual(self.client.get("/runs").status_code, 401)
        self.assertEqual(self.client.get("/runs/own-awaiting").status_code, 401)

    def test_requester_list_contains_only_own_runs(self):
        self.assertEqual(self.listed(REQUESTER), {"own-gathering", "own-awaiting"})
        self.assertEqual(
            self.listed(OTHER_REQUESTER),
            {"other-gathering", "other-awaiting-approver", "other-awaiting-legacy",
             "other-awaiting-reviewer", "other-finalized-approver"},
        )

    def test_approver_list_is_the_approver_queue_only(self):
        self.assertEqual(
            self.listed(APPROVER),
            {"own-awaiting", "other-awaiting-approver", "other-awaiting-legacy", "other-finalized-approver"},
        )

    def test_reviewer_list_is_the_reviewer_queue_only(self):
        self.assertEqual(self.listed(REVIEWER), {"other-awaiting-reviewer", "ownerless-finalized"})

    def test_admin_list_contains_everything(self):
        self.assertEqual(self.listed(ADMIN), {r.id for r in self.runs})

    def test_list_response_never_includes_other_users_rows_for_requester(self):
        body = self.client.get("/runs", headers=self.as_user(REQUESTER)).text
        for hidden in ("other-", "ownerless"):
            self.assertNotIn(hidden, body)

    # --- detail / transcript ---
    def test_requester_cannot_read_other_users_run_or_transcript(self):
        for run_id in ("other-gathering", "other-awaiting-approver", "other-finalized-approver", "ownerless-finalized"):
            res = self.client.get(f"/runs/{run_id}", headers=self.as_user(REQUESTER))
            self.assertEqual(res.status_code, 404, run_id)
            self.assertNotIn(SENTINEL, res.text)

    def test_unauthorized_and_nonexistent_are_indistinguishable(self):
        denied = self.client.get("/runs/other-awaiting-approver", headers=self.as_user(REQUESTER))
        missing = self.client.get("/runs/does-not-exist", headers=self.as_user(REQUESTER))
        self.assertEqual((denied.status_code, denied.json()), (missing.status_code, missing.json()))
        self.assertEqual(missing.status_code, 404)

    def test_nonexistent_run_is_404_for_every_role(self):
        for user in ALL_USERS:
            self.assertEqual(self.client.get("/runs/does-not-exist", headers=self.as_user(user)).status_code, 404)

    def test_owner_can_read_own_transcript(self):
        res = self.client.get("/runs/own-gathering", headers=self.as_user(REQUESTER))
        self.assertEqual(res.status_code, 200)
        self.assertIn(SENTINEL, res.text)

    def test_decider_reads_queue_transcript_but_not_in_progress_or_other_queue(self):
        ok = self.client.get("/runs/other-awaiting-approver", headers=self.as_user(APPROVER))
        self.assertEqual(ok.status_code, 200)
        self.assertIn(SENTINEL, ok.text)
        for run_id in ("other-gathering", "other-awaiting-reviewer"):
            res = self.client.get(f"/runs/{run_id}", headers=self.as_user(APPROVER))
            self.assertEqual(res.status_code, 404, run_id)
            self.assertNotIn(SENTINEL, res.text)
        self.assertEqual(self.client.get("/runs/other-awaiting-approver", headers=self.as_user(REVIEWER)).status_code, 404)

    def test_admin_reads_any_run_including_ownerless(self):
        for run in self.runs:
            self.assertEqual(self.client.get(f"/runs/{run.id}", headers=self.as_user(ADMIN)).status_code, 200)

    # --- related endpoints on a run ---
    def test_feedback_read_hides_other_users_runs(self):
        self.assertEqual(self.client.get("/runs/own-awaiting/feedback", headers=self.as_user(REQUESTER)).status_code, 200)
        for run_id in ("other-awaiting-approver", "does-not-exist"):
            self.assertEqual(
                self.client.get(f"/runs/{run_id}/feedback", headers=self.as_user(REQUESTER)).status_code, 404
            )

    def test_feedback_write_requires_visibility(self):
        body = {"rating": True, "note": None}
        denied = self.client.post("/runs/other-gathering/feedback", json=body, headers=self.as_user(APPROVER))
        self.assertEqual(denied.status_code, 403)  # in-progress draft of someone else
        denied = self.client.post("/runs/other-awaiting-approver/feedback", json=body, headers=self.as_user(REQUESTER))
        self.assertEqual(denied.status_code, 403)
        allowed = self.client.post("/runs/other-awaiting-approver/feedback", json=body, headers=self.as_user(APPROVER))
        self.assertEqual(allowed.status_code, 200)

    def test_attachment_upload_denied_without_visibility(self):
        files = {"file": ("note.txt", b"x")}
        for user, run_id in (
            (APPROVER, "other-gathering"), (REQUESTER, "other-awaiting-approver"), (REVIEWER, "other-awaiting-approver"),
        ):
            res = self.client.post(f"/runs/{run_id}/attachments", files=files, headers=self.as_user(user))
            self.assertEqual(res.status_code, 403, f"{user.id} -> {run_id}")


# ---------------------------------------------------------------- websocket
class WebSocketOwnershipTests(unittest.TestCase):
    """_owner_or_admin must match the REST rule: ownerless runs are admin-only."""

    def test_ownerless_run_is_not_open_to_everyone(self):
        ownerless = make_run("r", None, RunStatus.FINALIZED, "approver", with_event=False)
        self.assertFalse(ws_runs._owner_or_admin(ownerless, REQUESTER))
        self.assertFalse(ws_runs._owner_or_admin(ownerless, APPROVER))
        self.assertTrue(ws_runs._owner_or_admin(ownerless, ADMIN))

    def test_owner_and_non_owner(self):
        run = make_run("r", "req1", RunStatus.GATHERING, None, with_event=False)
        self.assertTrue(ws_runs._owner_or_admin(run, REQUESTER))
        self.assertFalse(ws_runs._owner_or_admin(run, OTHER_REQUESTER))
        self.assertTrue(ws_runs._owner_or_admin(run, ADMIN))


class WebSocketActionAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.settings = _settings()
        self.user = None
        self.runs = {}
        self.db = mock.MagicMock()
        self.db.get.side_effect = self._get
        for p in (
            mock.patch.object(ws_runs, "get_settings", return_value=self.settings),
            mock.patch.object(security, "get_settings", return_value=self.settings),
            mock.patch.object(ws_runs, "SessionLocal", return_value=self.db),
        ):
            p.start()
            self.addCleanup(p.stop)
        app = FastAPI()
        app.include_router(ws_runs.router)
        self.client = TestClient(app)

    def _get(self, model, key):
        return self.user if model is User else self.runs.get(key)

    def session(self, user):
        self.user = user
        token = security.create_session_token(user.id, user.role.value)
        return self.client.websocket_connect(
            "/ws/runs", headers={"origin": "https://app.example.com", "cookie": f"session={token}"}
        )

    def test_non_owner_cannot_message_or_patch_someone_elses_run(self):
        self.runs["theirs"] = make_run("theirs", "req2", RunStatus.GATHERING, None, with_event=False)
        with self.session(REQUESTER) as ws:
            ws.send_json({"action": "message", "run_id": "theirs", "message": "hi"})
            self.assertEqual(ws.receive_json()["detail"], "Not your request")
            ws.send_json({"action": "field_patch", "run_id": "theirs", "field": "amount", "value": 1})
            self.assertEqual(ws.receive_json()["detail"], "Not your request")

    def test_requester_cannot_act_on_ownerless_run(self):
        self.runs["orphan"] = make_run("orphan", None, RunStatus.GATHERING, None, with_event=False)
        with self.session(REQUESTER) as ws:
            ws.send_json({"action": "message", "run_id": "orphan", "message": "hi"})
            self.assertEqual(ws.receive_json()["detail"], "Not your request")

    def test_nonexistent_run_reports_not_found(self):
        with self.session(REQUESTER) as ws:
            ws.send_json({"action": "message", "run_id": "nope", "message": "hi"})
            self.assertEqual(ws.receive_json()["detail"], "Run not found")

    def test_owner_and_admin_are_allowed_through_the_ownership_gate(self):
        self.runs["mine"] = make_run("mine", "req1", RunStatus.GATHERING, None, with_event=False)
        card = SimpleNamespace(model_dump=lambda: {"type": "text", "content": "ok"})
        for user in (REQUESTER, ADMIN):
            with mock.patch.object(ws_runs, "_run_watched", mock.AsyncMock(return_value=card)):
                with self.session(user) as ws:
                    ws.send_json({"action": "message", "run_id": "mine", "message": "hi"})
                    self.assertEqual(ws.receive_json()["type"], "result", user.id)

    def test_decider_cannot_message_a_requesters_run(self):
        self.runs["theirs"] = make_run("theirs", "req2", RunStatus.AWAITING_APPROVAL, "approver", with_event=False)
        with self.session(APPROVER) as ws:
            ws.send_json({"action": "message", "run_id": "theirs", "message": "hi"})
            self.assertEqual(ws.receive_json()["detail"], "Not your request")


def _settings() -> Settings:
    with mock.patch.dict(os.environ):
        for name in ("JWT_SECRET_KEY", "COOKIE_SECURE", "ALLOWED_ORIGINS"):
            os.environ.pop(name, None)
        return Settings(_env_file=None, jwt_secret_key="s" * 40, allowed_origins="https://app.example.com")


if __name__ == "__main__":
    unittest.main()
