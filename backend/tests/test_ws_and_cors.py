"""
WebSocket origin/auth checks against the real /ws/runs route, and CORS
preflight behaviour for the frontend's actual request shapes. No database or
network: the LangGraph module (which opens a DB pool at import) is stubbed and
SessionLocal is faked.

Run from backend/:
    venv/bin/python -m unittest discover -s tests -t . -v
"""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

os.environ["JWT_SECRET_KEY"] = "t" * 48
os.environ["DATABASE_URL"] = "postgresql://invalid:invalid@127.0.0.1:1/none"

import jwt  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402
from sqlalchemy import create_engine, inspect  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from app.db.models import User, UserRole  # noqa: E402

from app.core.config import (  # noqa: E402
    CORS_ALLOW_HEADERS,
    CORS_ALLOW_METHODS,
    Settings,
    is_origin_allowed,
)

with mock.patch.dict(sys.modules, {"app.orchestrator.graph": mock.MagicMock()}):
    from app.routes import ws_runs  # noqa: E402

from app.core import security  # noqa: E402

SECRET = "s" * 40
TRUSTED = "https://app.example.com"
OTHER = "https://evil.example.net"


def make_settings(**overrides) -> Settings:
    with mock.patch.dict(os.environ):
        for name in ("JWT_SECRET_KEY", "COOKIE_SECURE", "ALLOWED_ORIGINS"):
            os.environ.pop(name, None)
        return Settings(_env_file=None, jwt_secret_key=SECRET, **overrides)


class OriginHelperTests(unittest.TestCase):
    def test_missing_origin_allowed(self):
        self.assertTrue(is_origin_allowed(None, []))
        self.assertTrue(is_origin_allowed(None, [TRUSTED]))

    def test_listed_origin_allowed_case_insensitively(self):
        self.assertTrue(is_origin_allowed(TRUSTED, [TRUSTED]))
        self.assertTrue(is_origin_allowed("HTTPS://APP.EXAMPLE.COM", [TRUSTED]))

    def test_unlisted_null_and_empty_rejected(self):
        for origin in (OTHER, "null", "", "https://app.example.com.evil.net", "http://app.example.com"):
            with self.subTest(origin=origin):
                self.assertFalse(is_origin_allowed(origin, [TRUSTED]))

    def test_port_scheme_and_trailing_slash_must_match_exactly(self):
        allowed = ["http://localhost:3000"]
        self.assertTrue(is_origin_allowed("http://localhost:3000", allowed))
        for origin in ("http://localhost:3001", "http://localhost", "https://localhost:3000", "http://localhost:3000/"):
            with self.subTest(origin=origin):
                self.assertFalse(is_origin_allowed(origin, allowed))

    def test_any_listed_origin_matches(self):
        allowed = [TRUSTED, "http://localhost:3000"]
        self.assertTrue(is_origin_allowed("http://localhost:3000", allowed))
        self.assertTrue(is_origin_allowed(TRUSTED, allowed))

    def test_empty_allowlist_rejects_any_browser_origin(self):
        self.assertFalse(is_origin_allowed(TRUSTED, []))


class WebSocketTests(unittest.TestCase):
    def setUp(self):
        self.settings = make_settings(allowed_origins=TRUSTED)
        self.user = SimpleNamespace(
            id="u1", name="Alice", email="alice@example.com", role=SimpleNamespace(value="requester")
        )
        self.db = mock.MagicMock()
        self.db.get.return_value = self.user
        patches = [
            mock.patch.object(ws_runs, "get_settings", return_value=self.settings),
            mock.patch.object(security, "get_settings", return_value=self.settings),
            mock.patch.object(ws_runs, "SessionLocal", return_value=self.db),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        app = FastAPI()
        app.include_router(ws_runs.router)
        self.client = TestClient(app)

    def token(self, role="requester") -> str:
        return security.create_session_token("u1", role)

    def connect(self, origin=TRUSTED, cookie=None):
        headers = {}
        if origin is not None:
            headers["origin"] = origin
        if cookie is not None:
            headers["cookie"] = f"{security.SESSION_COOKIE_NAME}={cookie}"
        return self.client.websocket_connect("/ws/runs", headers=headers)

    def assert_not_authenticated(self, **kwargs):
        with self.assertRaises(WebSocketDisconnect) as ctx:
            with self.connect(**kwargs):
                self.fail("Unauthorized WebSocket handshake must not complete")
        self.assertEqual(ctx.exception.code, 1008)

    # --- Origin ---
    def test_untrusted_origin_rejected_before_accept(self):
        with self.assertRaises(WebSocketDisconnect):
            with self.connect(origin=OTHER, cookie=self.token()):
                self.fail("handshake must not complete for an untrusted origin")
        self.db.get.assert_not_called()  # authentication never ran

    def test_null_origin_rejected(self):
        with self.assertRaises(WebSocketDisconnect):
            with self.connect(origin="null", cookie=self.token()):
                self.fail("handshake must not complete")

    def test_trusted_origin_with_valid_cookie_is_accepted(self):
        with self.connect(cookie=self.token()) as ws:
            ws.send_json({"action": "nope"})
            self.assertEqual(ws.receive_json()["detail"], "Unknown action 'nope'")

    def test_first_party_socket_ticket_cannot_authenticate_a_cookie_session(self):
        ticket = security.create_run_socket_ticket("u1")
        self.assertIsNone(security.decode_session_token(ticket))
        self.assertIsNone(security.decode_session_token(self.token(), purpose="run_socket"))
        with self.client.websocket_connect(
            "/ws/runs", headers={"origin": TRUSTED}, subprotocols=["ax-run", ticket],
        ) as ws:
            self.assertEqual(ws.accepted_subprotocol, "ax-run")
            ws.send_json({"action": "probe"})
            self.assertEqual(ws.receive_json()["detail"], "Unknown action 'probe'")

    def test_missing_origin_reaches_authentication(self):
        self.assert_not_authenticated(origin=None)
        with self.connect(origin=None, cookie=self.token()) as ws:
            ws.send_json({"action": "nope"})
            self.assertIn("Unknown action", ws.receive_json()["detail"])

    # --- Authentication failures (trusted origin) ---
    def test_no_cookie(self):
        self.assert_not_authenticated()

    def test_garbage_cookie(self):
        self.assert_not_authenticated(cookie="not-a-jwt")

    def test_cookie_signed_with_other_secret(self):
        forged = jwt.encode(
            {"sub": "u1", "role": "admin", "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
            "x" * 40,
            algorithm="HS256",
        )
        self.assert_not_authenticated(cookie=forged)

    def test_expired_cookie(self):
        expired = jwt.encode(
            {"sub": "u1", "role": "requester", "exp": datetime.now(timezone.utc) - timedelta(minutes=1)},
            SECRET,
            algorithm="HS256",
        )
        self.assert_not_authenticated(cookie=expired)

    def test_valid_token_for_deleted_user(self):
        self.db.get.return_value = None
        self.assert_not_authenticated(cookie=self.token())

    def test_demo_admin_cookie_is_refused(self):
        self.user.role.value = "admin"
        self.user.email = "admin@acme-demo.com"
        self.assert_not_authenticated(cookie=self.token("admin"))

    def test_real_admin_still_connects(self):
        self.user.role.value = "admin"
        self.user.email = "boss@example.com"
        with self.connect(cookie=self.token("admin")) as ws:
            ws.send_json({"action": "nope"})
            self.assertIn("Unknown action", ws.receive_json()["detail"])

    def test_deleted_user_on_open_socket_cannot_dispatch(self):
        with mock.patch.object(ws_runs, "_start_watched") as dispatch:
            with self.connect(cookie=self.token()) as ws:
                self.db.get.return_value = None
                ws.send_json({"action": "start", "message": "Synthetic"})
                with self.assertRaises(WebSocketDisconnect) as ctx:
                    ws.receive_json()
                self.assertEqual(ctx.exception.code, 1008)
            dispatch.assert_not_called()

    def test_role_change_on_open_socket_is_enforced_before_dispatch(self):
        with mock.patch.object(ws_runs, "_start_watched") as dispatch:
            with self.connect(cookie=self.token()) as ws:
                self.user.role.value = "approver"
                ws.send_json({"action": "start", "message": "Synthetic"})
                self.assertIn("Requires role", ws.receive_json()["detail"])
            dispatch.assert_not_called()

    def test_expired_open_socket_rejects_next_action_for_cookie_and_ticket(self):
        for purpose in (None, "run_socket"):
            with self.subTest(purpose=purpose):
                token = self.token() if purpose is None else security.create_run_socket_ticket("u1")
                claims = security.decode_session_token(token, purpose=purpose)
                expires = int(claims["exp"])
                ticket_connection = self.client.websocket_connect(
                    "/ws/runs", headers={"origin": TRUSTED}, subprotocols=["ax-run", token],
                ) if purpose else self.connect(cookie=token)
                clock = mock.Mock(return_value=expires - 1)
                card = SimpleNamespace(model_dump=lambda: {"type": "text"})
                async def finish_admitted(*args):
                    # Expiry during an admitted action must not interrupt its result.
                    clock.return_value = expires
                    return SimpleNamespace(id="synthetic", status="gathering"), card
                with mock.patch.object(ws_runs, "time", clock), mock.patch.object(
                    ws_runs, "_start_watched", side_effect=finish_admitted,
                ) as dispatch:
                    with ticket_connection as ws:
                        ws.send_json({"action": "start", "message": "Synthetic"})
                        self.assertEqual(ws.receive_json()["type"], "result")
                        ws.send_json({"action": "start", "message": "Second synthetic"})
                        with self.assertRaises(WebSocketDisconnect) as ctx:
                            ws.receive_json()
                        self.assertEqual(ctx.exception.code, 1008)
                    dispatch.assert_called_once()

    def test_two_actions_with_real_expiring_orm_sessions(self):
        # Only the synthetic users table, in memory; real commits expire ORM
        # attributes and close detaches instances as in production.
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        self.addCleanup(engine.dispose)
        User.__table__.create(engine)
        sessions = sessionmaker(bind=engine, expire_on_commit=True)
        with sessions() as db:
            user = User(email="synthetic@example.com", name="Synthetic", password_hash="unused", role=UserRole.REQUESTER)
            db.add(user)
            db.commit()
            user_id = user.id
        token = security.create_session_token(user_id, "requester")
        card = SimpleNamespace(model_dump=lambda: {"type": "text"})
        expired_users = []

        def commit_action(db, name, message, callback, actor_id):
            user = db.get(User, actor_id)
            user.name = message
            db.commit()
            self.assertTrue(inspect(user).expired)
            expired_users.append(user)
            return SimpleNamespace(id=actor_id, status="gathering"), card

        with mock.patch.object(ws_runs, "SessionLocal", sessions), mock.patch.object(
            ws_runs.graph, "start_run", side_effect=commit_action,
        ) as graph_call:
            with self.connect(cookie=token) as ws:
                for message in ("First synthetic", "Second synthetic"):
                    ws.send_json({"action": "start", "message": message})
                    self.assertEqual(ws.receive_json()["type"], "result")
            self.assertEqual(graph_call.call_count, 2)
        self.assertTrue(all(inspect(user).detached and inspect(user).expired for user in expired_users))
        with sessions() as db:
            self.assertEqual(db.get(User, user_id).name, "Second synthetic")

    # --- Errors are generic on the wire, detailed (but safe) in the log ---
    def test_action_failure_returns_generic_error_and_logs_no_exception_text(self):
        leaked = "INSERT INTO runs VALUES ('my private expense request') password=hunter2"
        failing = mock.AsyncMock(side_effect=RuntimeError(leaked))
        with mock.patch.object(ws_runs, "_start_watched", failing), self.assertLogs(
            ws_runs.logger, level="ERROR"
        ) as logs:
            with self.connect(cookie=self.token()) as ws:
                ws.send_json({"action": "start", "message": "my private expense request"})
                detail = ws.receive_json()["detail"]
                ws.send_json({"action": "nope"})  # connection stays usable
                self.assertIn("Unknown action", ws.receive_json()["detail"])
        self.assertTrue(detail.startswith("Something went wrong"))
        self.assertNotIn("INSERT", detail)
        self.assertNotIn("hunter2", detail)
        ref = detail.split("ref ")[1].rstrip(")")
        log_text = "\n".join(logs.output)
        self.assertIn(ref, log_text)
        self.assertIn("RuntimeError", log_text)
        self.assertIn("user_id=u1", log_text)
        for secret_bit in ("hunter2", "INSERT", "private expense"):
            self.assertNotIn(secret_bit, log_text)

    def test_malformed_payload_returns_generic_error(self):
        with self.assertLogs(ws_runs.logger, level="ERROR"):
            with self.connect(cookie=self.token()) as ws:
                ws.send_json({"action": "message"})  # no run_id
                detail = ws.receive_json()["detail"]
        self.assertTrue(detail.startswith("Something went wrong"))
        self.assertNotIn("run_id", detail)

    # --- Authorization after authentication ---
    def test_approver_cannot_start_a_run(self):
        self.user.role.value = "approver"
        with self.connect(cookie=self.token("approver")) as ws:
            ws.send_json({"action": "start", "message": "x"})
            self.assertIn("Requires role", ws.receive_json()["detail"])

    def test_requester_cannot_approve(self):
        with self.connect(cookie=self.token()) as ws:
            ws.send_json({"action": "approval", "run_id": "r1", "approved": True})
            self.assertIn("Requires role", ws.receive_json()["detail"])


class CorsPreflightTests(unittest.TestCase):
    """Mirrors the middleware wiring in app/main.py (which cannot be imported
    here because it opens a DB pool) using the same constants."""

    def setUp(self):
        app = FastAPI()
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[TRUSTED],
            allow_credentials=True,
            allow_methods=CORS_ALLOW_METHODS,
            allow_headers=CORS_ALLOW_HEADERS,
        )

        @app.get("/ping")
        def ping():
            return {"ok": True}

        self.client = TestClient(app)

    def preflight(self, method, headers="content-type", origin=TRUSTED):
        return self.client.options(
            "/ping",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": method,
                "Access-Control-Request-Headers": headers,
            },
        )

    def test_frontend_request_shapes_are_allowed(self):
        # Methods and headers actually used by frontend/src/lib/api.ts.
        for method in ("GET", "POST", "PATCH", "DELETE"):
            with self.subTest(method=method):
                res = self.preflight(method)
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.headers["access-control-allow-origin"], TRUSTED)
                self.assertEqual(res.headers["access-control-allow-credentials"], "true")

    def test_unlisted_origin_gets_no_allow_origin(self):
        res = self.preflight("POST", origin=OTHER)
        self.assertEqual(res.status_code, 400)
        self.assertNotIn("access-control-allow-origin", res.headers)

    def test_unused_method_and_custom_header_rejected(self):
        self.assertEqual(self.preflight("PUT").status_code, 400)
        self.assertEqual(self.preflight("POST", headers="x-custom").status_code, 400)

    def test_simple_response_echoes_only_the_listed_origin(self):
        res = self.client.get("/ping", headers={"Origin": OTHER})
        self.assertNotIn("access-control-allow-origin", res.headers)
        res = self.client.get("/ping", headers={"Origin": TRUSTED})
        self.assertEqual(res.headers["access-control-allow-origin"], TRUSTED)


if __name__ == "__main__":
    unittest.main()
