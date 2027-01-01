"""Offline HTTP-boundary tests for minimal public telemetry and admin RBAC."""
import json
import os
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ["JWT_SECRET_KEY"] = "t" * 48
os.environ["DATABASE_URL"] = "postgresql://invalid:invalid@127.0.0.1:1/none"

from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.core import security
from app.db.session import get_db
from app.routes import visitor_activity as activity
from app.routes import auth

ORIGIN = "https://public.example.test"
PAYLOAD = {"page": "/", "referral": "github.com"}
NOW = datetime(2026, 12, 29, 8, 45, tzinfo=timezone.utc)


class VisitorEndpointTests(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(activity.router)
        self.app.include_router(auth.router)
        self.db = Mock()
        self.app.dependency_overrides[get_db] = lambda: self.db
        self.settings = SimpleNamespace(allowed_origins=ORIGIN, visitor_activity_enabled=True)
        self.record = Mock(return_value=True)
        for p in (
            patch.object(activity, "get_settings", return_value=self.settings),
            patch.object(activity, "record", self.record),
            patch.object(activity, "limiter", activity.MinuteLimiter()),
            patch.object(activity, "attempt_limiter", activity.MinuteLimiter(activity.ATTEMPTS_PER_MINUTE)),
            patch.object(auth, "get_settings", return_value=self.settings),
            patch.object(activity, "utc_now", return_value=NOW),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)

    def post(self, payload=PAYLOAD, **kwargs):
        return self.client.post("/visitor-activity", headers={"origin": ORIGIN}, json=payload, **kwargs)

    def test_collect_only_fixed_fields_and_ignore_spoofed_location(self):
        reply = self.client.post("/visitor-activity", json=PAYLOAD, headers={
            "origin": ORIGIN, "x-forwarded-for": "203.0.113.1", "x-real-ip": "203.0.113.2",
            "x-vercel-ip-country": "US", "referer": "https://private.invalid/?token=synthetic",
            "user-agent": "test-agent",
        })
        self.assertEqual(reply.status_code, 204)
        self.assertEqual(reply.headers["cache-control"], "no-store")
        db, event, now = self.record.call_args.args
        self.assertEqual(event.model_dump(), PAYLOAD)
        self.assertEqual(now, NOW)
        self.assertIs(db, self.db)

    def test_exact_origin_required(self):
        for origin in (None, "null", "https://public.example.test.evil.test"):
            r = self.client.post("/visitor-activity", json=PAYLOAD, headers={"origin": origin} if origin else {})
            self.assertEqual(r.status_code, 403)
        self.record.assert_not_called()

    def test_disabled_and_opt_out(self):
        self.settings.visitor_activity_enabled = False
        self.assertEqual(self.post().status_code, 204)
        self.settings.visitor_activity_enabled = True
        for opt_out in ("dnt", "sec-gpc"):
            self.assertEqual(self.client.post("/visitor-activity", json=PAYLOAD,
                headers={"origin": ORIGIN, opt_out: "1"}).status_code, 204)
        for header, value in (("cookie", "synthetic=session"), ("authorization", "Bearer synthetic")):
            self.assertEqual(self.client.post("/visitor-activity", json=PAYLOAD,
                 headers={"origin": ORIGIN, header: value}).status_code, 204)
        self.record.assert_not_called()

    def test_reject_private_urls_and_unknown_fields_without_echo(self):
        for item in (
            {"page": "/workspace", "referral": "github.com"},
            {"page": "/?token=SENTINEL", "referral": "github.com"},
            {"page": "/demo", "referral": "https://github.com/user?token=SENTINEL"},
            {"page": "/demo", "referral": "personal.invalid"},
            {**PAYLOAD, "ip": "203.0.113.1"},
            {**PAYLOAD, "email": "SENTINEL@example.com"},
            {**PAYLOAD, "country": "US"},
        ):
            r = self.post(item)
            self.assertEqual(r.status_code, 400)
            self.assertNotIn("SENTINEL", r.text)
        self.record.assert_not_called()

    def test_limit_request_payload_and_content_type(self):
        r = self.client.post("/visitor-activity", content=b"x" * 513,
                             headers={"origin": ORIGIN, "content-type": "application/json"})
        self.assertEqual(r.status_code, 413)
        r = self.client.post("/visitor-activity", content=iter([b"x" * 256, b"x" * 257]),
                             headers={"origin": ORIGIN, "content-type": "application/json"})
        self.assertEqual(r.status_code, 413)
        self.assertEqual(self.client.post("/visitor-activity", content="not json",
                             headers={"origin": ORIGIN}).status_code, 415)
        self.record.assert_not_called()

    def test_global_minute_and_database_quota(self):
        with patch.object(activity, "monotonic", return_value=600):
            for _ in range(activity.PER_MINUTE):
                self.assertEqual(self.post().status_code, 204)
            self.assertEqual(self.post().status_code, 429)
        self.assertEqual(self.record.call_count, activity.PER_MINUTE)
        with patch.object(activity, "monotonic", return_value=660):
            self.record.return_value = False
            self.assertEqual(self.post().status_code, 429)

    def test_invalid_requests_do_not_deplete_valid_event_bucket(self):
        with patch.object(activity, "monotonic", return_value=600):
            for _ in range(activity.PER_MINUTE):
                self.assertEqual(self.post({"page": "/private", "referral": "internal"}).status_code, 400)
            for _ in range(activity.PER_MINUTE):
                self.assertEqual(self.post().status_code, 204)
            self.assertEqual(self.post().status_code, 429)
            for _ in range(activity.ATTEMPTS_PER_MINUTE - activity.PER_MINUTE * 2 - 1):
                self.assertEqual(self.post({"page": "/private", "referral": "internal"}).status_code, 400)
            self.assertEqual(self.post({"page": "/private", "referral": "internal"}).status_code, 429)
        self.assertEqual(self.record.call_count, activity.PER_MINUTE)

    def test_anonymous_eligibility_is_fail_closed_no_database_or_body(self):
        response = self.client.get("/auth/visitor-eligibility", headers={"origin": ORIGIN})
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.content, b"")
        for headers in ({"cookie": "session=invalid"}, {"authorization": "Bearer synthetic"}, {"dnt": "1"},
                        {"sec-gpc": "1"}, {"origin": "https://evil.test"}):
            response = self.client.get("/auth/visitor-eligibility", headers={"origin": ORIGIN, **headers})
            self.assertEqual(response.status_code, 403)
            self.assertEqual(response.content, b"")
        self.settings.visitor_activity_enabled = False
        self.assertEqual(self.client.get("/auth/visitor-eligibility").status_code, 403)
        self.record.assert_not_called()
        self.db.assert_not_called()

    def test_db_failure_is_safe(self):
        self.record.side_effect = RuntimeError("SENTINEL SECRET")
        r = self.post()
        self.assertEqual(r.status_code, 503)
        self.assertNotIn("SENTINEL", r.text)
        self.db.rollback.assert_called_once()

    def test_enabled_admin_rejects_unverified_storage(self):
        self.db.get.return_value = SimpleNamespace(role=SimpleNamespace(value="admin"), email="owner@example.test")
        self.client.cookies.set(security.SESSION_COOKIE_NAME, security.create_session_token("test-user", "admin"))
        self.db.scalar.return_value = False
        response = self.client.get("/admin/visitor-activity")
        self.assertEqual(response.status_code, 503)
        self.db.scalars.assert_not_called()

    def test_admin_only_no_demo_admin_and_cache_disabled(self):
        self.assertEqual(self.client.get("/admin/visitor-activity").status_code, 401)
        for role in ("requester", "approver", "reviewer", "admin"):
            email = "test@acme-demo.com" if role == "admin" else "person@example.test"
            self.db.get.return_value = SimpleNamespace(role=SimpleNamespace(value=role), email=email)
            token = security.create_session_token("test-user", role)
            self.client.cookies.set(security.SESSION_COOKIE_NAME, token)
            self.assertEqual(self.client.get("/admin/visitor-activity").status_code,
                             401 if role == "admin" else 403)
        self.db.scalars.assert_not_called()
        self.db.get.return_value = SimpleNamespace(role=SimpleNamespace(value="admin"), email="owner@example.test")
        self.db.scalar.side_effect = [True, activity.DAILY_LIMIT]
        self.db.scalars.return_value.all.return_value = [
            SimpleNamespace(occurred_at=NOW, page="/", referral="github.com")
        ]
        response = self.client.get("/admin/visitor-activity")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.json()["daily_count"], activity.DAILY_LIMIT)
        self.assertEqual(response.json()["daily_limit"], activity.DAILY_LIMIT)
        self.assertEqual(response.json()["events"], [{
            "occurred_at": NOW.isoformat(), "page": "/", "referral": "github.com",
            "country": None, "network_prefix": None
        }])
        sql = str(self.db.scalars.call_args.args[0])
        self.assertIn("ax_visitors_private.events.occurred_at >=", sql)
        self.assertIn("LIMIT", sql)
        self.db.scalars.reset_mock()
        self.settings.visitor_activity_enabled = False
        self.assertEqual(self.client.get("/admin/visitor-activity").json()["enabled"], False)
        self.db.scalars.assert_not_called()
