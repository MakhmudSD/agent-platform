"""Record real FastAPI responses over a disposable Unix-socket PostgreSQL database."""
import json
import os
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

from sqlalchemy.engine import make_url

uri = make_url(os.environ["DATABASE_URL"])
directory = Path(uri.query.get("host", ""))
assert uri.database == "ax_replay" and directory.parent == Path("/tmp")
assert directory.name.startswith("ax-replay.") and (directory / "data/PG_VERSION").is_file()

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.security import hash_password
from app.db.models import Base, User, UserRole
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
    for path in ("users", "usage", "feedback"):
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
    assert provider.call_count == 0
    assert clients["admin"].get("/admin/usage").json()["totals"]["calls"] == 0
    print(json.dumps(records, indent=2, ensure_ascii=False))
