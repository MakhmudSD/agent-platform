"""Record real FastAPI responses over a disposable Unix-socket PostgreSQL database."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

from sqlalchemy import event as sql_event, text
from sqlalchemy.engine import make_url

uri = make_url(os.environ["DATABASE_URL"])
directory = Path(uri.query.get("host", ""))
assert uri.database == "ax_replay" and directory.parent == Path("/tmp")
assert directory.name.startswith("ax-replay.") and (directory / "data/PG_VERSION").is_file()

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.security import hash_password
from app.db.models import Base, Notification, Run, RunEvent, RunStatus, User, UserRole
from app.db.session import engine, SessionLocal
from app.routes import admin, auth, expenses
from app.services import llm

app = FastAPI()
for module in (auth, expenses, admin):
    app.include_router(module.router)
# PolicyDocs stores embeddings, which this deterministic expense graph never reads.
Base.metadata.create_all(engine, tables=[table for table in Base.metadata.sorted_tables if table.name != "policy_docs"])
identities = [
    ("employee", UserRole.REQUESTER, "Employee"),
    ("other", UserRole.REQUESTER, "Other employee"),
    ("finance", UserRole.REVIEWER, "Finance"),
    ("budget", UserRole.APPROVER, "Budget Owner"),
    ("admin", UserRole.ADMIN, "Admin"),
]
password = "recording-only-password"
digest = hash_password(password)
with SessionLocal() as db:
    db.add_all([User(email=f"{key}@example.org", role=role, name=name, password_hash=digest) for key, role, name in identities])
    db.commit()
clients = {}
for key, _, _ in identities:
    client = TestClient(app)
    assert client.post("/auth/login", json={"email": f"{key}@example.org", "password": password}).status_code == 200
    clients[key] = client

assert TestClient(app).get("/admin/users").status_code == 401
for role in ("employee", "other", "finance", "budget"):
    for path in ("users", "usage", "feedback", "expense-backlog"):
        assert clients[role].get(f"/admin/{path}").status_code == 403
admins = clients["admin"].get("/admin/users").json()
assert len(admins) == len(identities) and all("password_hash" not in user for user in admins)
admin_id = next(user["id"] for user in admins if user["role"] == "admin")
assert clients["admin"].delete(f"/admin/users/{admin_id}").status_code == 400
assert clients["admin"].patch(f"/admin/users/{admin_id}", json={"role": "requester"}).status_code == 400

records = []
with patch.object(llm.genai.GenerativeModel, "generate_content", side_effect=AssertionError("Model provider is not allowed")) as provider:
    for index, amount, title in [
        (1, "3000.00", "Platform Engineering Conference"),
        (2, "3000.01", "Distributed Systems Training"),
    ]:
        request_id = str(UUID(int=index))
        kind = "conference" if index == 1 else "training"
        path = f"/expenses/{request_id}"
        body = {"id": request_id, "details": {
            "title": title, "kind": kind, "amount": amount, "event_date": "2027-02-12",
            "cost_center": "ENG", "justification": "Synthetic team development request.",
        }}
        submitted = clients["employee"].post("/expenses", json=body)
        assert submitted.status_code == 201
        snapshot = submitted.json()
        assert clients["other"].get("/expenses").json() == []
        assert clients["other"].get(path).status_code == 404
        duplicate = clients["employee"].post("/expenses", json=body)
        assert duplicate.status_code == 201 and len(duplicate.json()["timeline"]) == 1
        history, blocked = [], None

        def capture(state):
            event = state["timeline"][-1]
            history.append({"action": event["action"], "actor": event["actor"], "status": state["status"], "note": event["note"]})

        def command(role, action, version, note=None):
            return clients[role].post(path + "/commands", json={"action": action, "version": version, "note": note})

        capture(snapshot)
        if index == 1:
            assert snapshot["status"] == "budget_owner"
            decision = command("budget", "approve", 1)
        else:
            assert snapshot["status"] == "finance"
            denied = command("budget", "approve", 1)
            assert denied.status_code == 404
            blocked = {"actor": "Budget Owner", "at_version": 1, "before": "Finance handoff", "http_status": denied.status_code}
            handed = command("finance", "resolve_exception", 1, "Finance documented the one-cent policy exception.")
            assert handed.status_code == 200 and handed.json()["status"] == "budget_owner"
            capture(handed.json())
            assert command("budget", "decline", 1, "Old version").status_code == 409
            decision = command("budget", "decline", 2, "This quarter's training budget is already committed.")
        assert decision.status_code == 200
        capture(decision.json())
        engine.dispose()
        stored = clients["employee"].get(path).json()
        assert stored["timeline"] == decision.json()["timeline"]
        assert stored["status"] == ("approved" if index == 1 else "declined")
        records.append({
            "id": "standard" if index == 1 else "exception", "title": title, "amount": amount,
            "kind": kind, "route": snapshot["status"], "evidence": snapshot["evidence"], "history": history,
            "blocked_attempt": blocked,
        })
    with patch.object(expenses, "structured_call", side_effect=TimeoutError("Synthetic")):
        assert clients["employee"].post("/expenses/suggest", json={"description": "Synthetic expense description"}).status_code == 503
    # Request changes and resubmit from immutable snapshots using real API/database.
    id3 = str(UUID(int=3))
    path3 = f"/expenses/{id3}"
    body3 = {"id": id3, "details": {**body["details"], "title": "Synthetic revised request", "amount": "3000.00"}}
    original = clients["employee"].post("/expenses", json=body3)
    assert original.status_code == 201
    get_backlog = lambda: clients["admin"].get("/admin/expense-backlog").json()
    assert [row["id"] for row in get_backlog()] == [id3], "completed requests must stay out"
    assert get_backlog()[0]["responsible_role"] == "Budget Owner"
    assert clients["budget"].post(path3 + "/commands", json={"action": "request_changes", "version": 1}).status_code == 409
    returned = clients["budget"].post(path3 + "/commands", json={
        "action": "request_changes", "version": 1, "note": "Add the mandatory course materials cost to the amount.",
    })
    assert returned.status_code == 200 and returned.json()["status"] == "changes_requested"
    assert get_backlog()[0]["responsible_role"] == "Employee"
    revised_details = {**body3["details"], "amount": "3000.01"}
    command3 = {"action": "submit", "version": 2, "details": revised_details}
    assert returned.json()["version"] == command3["version"]
    for hidden_role in ("other", "budget", "finance"):
        assert clients[hidden_role].get(path3).status_code == 404
        assert clients[hidden_role].post(path3 + "/commands", json=command3).status_code == 404
    admin_current = clients["admin"].get(path3)
    assert admin_current.status_code == 200 and admin_current.json()["version"] == command3["version"]
    denied_admin = clients["admin"].post(path3 + "/commands", json=command3)
    assert denied_admin.status_code == 409
    assert denied_admin.json()["detail"] == "This action is unavailable for the current request and role."
    assert clients["employee"].get(path3).json()["timeline"] == returned.json()["timeline"]
    assert clients["employee"].post(path3 + "/commands", json={"action": "submit", "version": 2}).status_code == 409
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: clients["employee"].post(path3 + "/commands", json=command3), (1, 2)))
    assert sorted(r.status_code for r in results) == [200, 409]
    saved = clients["employee"].get(path3).json()
    assert saved["status"] == "finance" and saved["version"] == 3
    assert get_backlog()[0]["responsible_role"] == "Finance"
    revision_history = []
    for event, state in zip(saved["timeline"], [original.json(), returned.json(), saved], strict=True):
        details = event["submitted_details"]
        policy = event["policy_evidence"]
        revision_history.append({
            "action": event["action"], "actor": event["actor"], "status": state["status"], "note": event["note"],
            "amount": details["amount"] if details else None, "section": policy["section"] if policy else None,
        })
    records.append({
        "id": "revision", "title": saved["details"]["title"], "amount": original.json()["details"]["amount"],
        "revised_amount": saved["details"]["amount"], "kind": saved["details"]["kind"], "route": original.json()["status"],
        "evidence": original.json()["evidence"], "history": revision_history, "blocked_attempt": None,
    })
    assert [event["action"] for event in saved["timeline"]] == ["submit", "request_changes", "submit"]
    assert saved["timeline"][0]["submitted_details"]["amount"] == "3000.00"
    assert saved["timeline"][0]["policy_evidence"]["section"] == "2.1"
    assert saved["timeline"][1]["note"] == "Add the mandatory course materials cost to the amount."
    assert saved["timeline"][2]["submitted_details"]["amount"] == "3000.01"
    assert saved["timeline"][2]["policy_evidence"]["section"] == "2.2"
    assert clients["budget"].get(path3).status_code == 404
    assert clients["finance"].get(path3).status_code == 200
    assert clients["finance"].post(path3 + "/commands", json=command3).status_code == 409
    assert clients["admin"].post(path3 + "/commands", json={**command3, "version": 3}).status_code == 409
    assert clients["admin"].post(path3 + "/commands", json={"action": "approve", "version": 3}).status_code == 409
    assert clients["budget"].post(path3 + "/commands", json={"action": "approve", "version": 1}).status_code == 404
    with SessionLocal() as db:
        assert db.query(Notification).filter_by(run_id=id3, type="needs_review").count() == 1

    cleared = clients["finance"].post(path3 + "/commands", json={
        "action": "resolve_exception", "version": 3, "note": "Finance cleared only the prior amount.",
    })
    assert cleared.status_code == 200 and cleared.json()["status"] == "budget_owner"
    returned_again = clients["budget"].post(path3 + "/commands", json={
        "action": "request_changes", "version": 4, "note": "Remove the optional purchase.",
    })
    assert returned_again.status_code == 200 and get_backlog()[0]["responsible_role"] == "Employee"
    assert clients["budget"].post(path3 + "/commands", json={"action": "approve", "version": 4}).status_code == 404
    downward = clients["employee"].post(path3 + "/commands", json={
        "action": "submit", "version": 5, "details": {**revised_details, "amount": "2999.00"},
    })
    assert downward.status_code == 200
    lower = downward.json()
    assert lower["status"] == "budget_owner" and lower["evidence"]["section"] == "2.1"
    assert lower["finance_note"] is None and lower["version"] == 6
    assert [(event["submitted_details"]["amount"], event["policy_evidence"]["section"])
            for event in lower["timeline"] if event["action"] == "submit"] == [
        ("3000.00", "2.1"), ("3000.01", "2.2"), ("2999.00", "2.1"),
    ]
    assert "Finance cleared only the prior amount." in [event["note"] for event in lower["timeline"]]
    assert [row["id"] for row in get_backlog()] == [id3]
    assert get_backlog()[0]["responsible_role"] == "Budget Owner"
    assert clients["finance"].get(path3).status_code == 404
    assert clients["budget"].post(path3 + "/commands", json={"action": "approve", "version": 4}).status_code == 409
    assert clients["budget"].post(path3 + "/commands", json={"action": "approve", "version": 6}).status_code == 200
    assert clients["employee"].post(path3 + "/commands", json={**command3, "version": 7}).status_code == 409
    assert clients["budget"].post(path3 + "/commands", json={
        "action": "request_changes", "version": 7, "note": "Cannot reopen a terminal decision.",
    }).status_code == 409
    assert get_backlog() == []
    # An increase that remains above policy threshold cannot reuse Finance clearance.
    id4 = str(UUID(int=4))
    path4 = f"/expenses/{id4}"
    over_details = {**body3["details"], "amount": "3200.00"}
    over = clients["employee"].post("/expenses", json={"id": id4, "details": over_details})
    assert over.status_code == 201 and over.json()["status"] == "finance"
    prior_approval = clients["finance"].post(path4 + "/commands", json={
        "action": "resolve_exception", "version": 1, "note": "Finance cleared only the original $3,200.",
    })
    assert prior_approval.status_code == 200 and prior_approval.json()["status"] == "budget_owner"
    change = clients["budget"].post(path4 + "/commands", json={
        "action": "request_changes", "version": 2, "note": "Include the additional registration cost.",
    })
    assert change.status_code == 200 and change.json()["status"] == "changes_requested"
    higher = clients["employee"].post(path4 + "/commands", json={
        "action": "submit", "version": 3, "details": {**over_details, "amount": "3600.00"},
    })
    assert higher.status_code == 200
    higher_record = higher.json()
    assert higher_record["status"] == "finance" and higher_record["version"] == 4
    assert higher_record["finance_note"] is None
    assert higher_record["timeline"][:-1] == change.json()["timeline"]
    assert [(event["submitted_details"]["amount"], event["policy_evidence"]["section"])
            for event in higher_record["timeline"] if event["action"] == "submit"] == [
        ("3200.00", "2.2"), ("3600.00", "2.2"),
    ]
    assert higher_record["timeline"][1]["note"] == "Finance cleared only the original $3,200."
    assert clients["budget"].post(path4 + "/commands", json={"action": "approve", "version": 4}).status_code == 404
    assert [(row["id"], row["responsible_role"]) for row in get_backlog()] == [(id4, "Finance")]
    # Status age derives from successful transitions, not record edits or retries.
    higher_stage_start = get_backlog()[0]["stage_entered_at"]
    assert datetime.fromisoformat(higher_stage_start) > datetime.fromisoformat(saved["timeline"][-1]["created_at"])
    assert datetime.fromisoformat(higher_stage_start) == datetime.fromisoformat(higher_record["timeline"][-1]["created_at"])
    id5 = str(UUID(int=5))
    latest = clients["employee"].post("/expenses", json={"id": id5, "details": {**over_details, "title": "Other pending review"}})
    assert latest.status_code == 201
    assert [row["id"] for row in get_backlog()] == [id4, id5]
    with SessionLocal() as db:
        db.get(Run, id4).archived = True  # advances generic Run.updated_at
        db.commit()
    assert [row["id"] for row in get_backlog()] == [id4, id5]
    assert get_backlog()[0]["stage_entered_at"] == higher_stage_start
    rejected_attempt = clients["finance"].post(path4 + "/commands", json={"action": "resolve_exception", "version": 3})
    assert rejected_attempt.status_code == 409
    assert get_backlog()[0]["stage_entered_at"] == higher_stage_start

    with SessionLocal() as db:
        run = db.get(Run, id4)
        previous = datetime.fromisoformat(higher_stage_start)
        run.draft = {**run.draft, "version": 6}
        # Synthetic history from a possible future same-stage action: same
        # outcome, distinct version, tied timestamp, and intentionally lower ID.
        later = previous + timedelta(seconds=1)
        for version, event_id in [(5, 5), (6, 4)]:
            db.add(RunEvent(id=str(UUID(int=event_id)), run_id=id4, event_type="expense_action", created_at=later, payload={
                "action": "submit", "version": version, "policy_evidence": {"outcome": "exception"},
            }))
        db.add(RunEvent(run_id=id4, event_type="test_unrelated_metadata", created_at=later + timedelta(seconds=1), payload={}))
        db.commit()
    assert get_backlog()[0]["stage_entered_at"] == higher_stage_start

    # Two runs with the same entered-at timestamp must sort by ID, not query order.
    id6, id7, id8 = (str(UUID(int=i)) for i in (6, 7, 8))
    with SessionLocal() as db:
        owner_id = db.get(Run, id4).user_id
        for ident in (id6, id7, id8):
            db.add(Run(id=ident, user_id=owner_id, requester_name="Test history", workflow_type="expense_preapproval",
                       status=RunStatus.AWAITING_APPROVAL, routed_to="reviewer",
                       draft={"details": {"title": "Synthetic historical row"}, "expense_status": "finance", "version": 1}))
        db.flush()
        entered = datetime.fromisoformat(higher_stage_start)
        for ident in (id6, id7):
            # id6 has a matching event at the same time; id7 disagrees with its stored stage.
            db.add(RunEvent(run_id=ident, event_type="expense_action", created_at=entered, payload={
                "action": "submit", "version": 1, "policy_evidence": {"outcome": "exception" if ident == id6 else "standard"},
            }))
        db.commit()
    backlog = get_backlog()
    assert [row["id"] for row in backlog] == [id4, id6, id5, id7, id8]
    assert [row["stage_entered_at"] for row in backlog[-2:]] == [None, None]

    if os.environ.get("AX_STAGE_QUERY_PLAN"):
        # Benchmark only disposable synthetic history, not production records.
        with engine.begin() as conn:
            conn.execute(text("""INSERT INTO runs (id, requester_name, workflow_type, status, draft, archived, created_at, updated_at)
                SELECT md5('ax-terminal-' || n)::uuid, 'Synthetic terminal', 'expense_preapproval',
                       'FINALIZED', '{}'::jsonb, false, now(), now()
                FROM generate_series(1, 2000) n"""))
            conn.execute(text("""INSERT INTO run_events (id, run_id, event_type, payload, created_at)
                SELECT md5('ax-terminal-event-' || n)::uuid, md5('ax-terminal-' || n)::uuid,
                       'expense_action', jsonb_build_object('action','approve','version',1), now()
                FROM generate_series(1, 2000) n"""))
            conn.execute(text("ANALYZE runs"))
            conn.execute(text("ANALYZE run_events"))
        captured = []
        def remember(_conn, _cursor, statement, parameters, _context, _many):
            if statement.startswith("WITH pending_expenses AS"):
                captured.append((statement, parameters))
        sql_event.listen(engine, "before_cursor_execute", remember)
        assert [row["id"] for row in get_backlog()] == [id4, id6, id5, id7, id8]
        sql_event.remove(engine, "before_cursor_execute", remember)
        assert len(captured) == 1
        with engine.connect() as conn:
            statement, parameters = captured[0]
            for line in conn.exec_driver_sql("EXPLAIN (ANALYZE, BUFFERS) " + statement, parameters).scalars():
                print(line, file=sys.stderr)
    assert provider.call_count == 0
    assert clients["admin"].get("/admin/usage").json()["totals"]["calls"] == 0
    print(json.dumps(records, indent=2, ensure_ascii=False))
