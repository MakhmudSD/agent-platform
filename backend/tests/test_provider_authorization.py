"""Offline tests for caller authorization and upstream credential rejection."""
import json
import os
import socket
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ["JWT_SECRET_KEY"] = "t" * 48
os.environ["DATABASE_URL"] = "postgresql://invalid:invalid@127.0.0.1:1/none"

import jwt
import requests
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.core import security
from app.db.models import Run, User
from app.db.session import get_db
from app.routes import expenses
from app.services import embedding, llm
from tests.test_run_authorization import runs_routes

SECRET = "x" * 48
MODEL = "gemini-3.6-flash"
SENTINEL = "PRIVATE-RESPONSE-BODY-NOT-LOGGED"


class ProviderBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.settings = SimpleNamespace(
            gemini_api_key="dummy-synthetic-test-key", llm_model=MODEL,
            llm_fallback_model="never-on-auth-error", llm_max_output_tokens=128,
            provider_timeout_seconds=3, llm_input_price_per_million_usd=1,
            llm_output_price_per_million_usd=2, embedding_model="models/gemini-embedding-001",
        )
        self.calls = []
        self.addCleanup(setattr, llm, "_configured", False)
        llm._configured = False
        for p in (patch.object(llm, "get_settings", return_value=self.settings),
                  patch.object(embedding, "get_settings", return_value=self.settings),
                  patch("socket.socket.connect", side_effect=AssertionError("Network prohibited"))):
            p.start()
            self.addCleanup(p.stop)

    def fake_send(self, status):
        def send(adapter, request, **kwargs):
            self.calls.append(request.method)
            response = requests.Response()
            response.status_code = status
            response.request = request
            response.url = request.url
            response._content = json.dumps({"error": {"code": status, "message": SENTINEL,
                "status": "UNAUTHENTICATED" if status == 401 else "PERMISSION_DENIED"}}).encode()
            return response
        return send

    def test_real_sdk_auth_rejection_once_for_generation_and_embedding(self):
        from pydantic import BaseModel
        class Contract(BaseModel):
            ready: bool
        for status in (401, 403):
            for call in (lambda: llm.structured_call("Only answer JSON", "synthetic", contract=Contract),
                         lambda: embedding.embed_text("synthetic")):
                self.calls.clear()
                with self.subTest(status=status, call=call), patch.object(
                    requests.adapters.HTTPAdapter, "send", self.fake_send(status)
                ), self.assertLogs(llm.logger, level="WARNING") as logs, self.assertRaises(llm.ProviderAuthorizationError) as raised:
                    call()
                self.assertEqual(self.calls, ["POST"])
                self.assertIn(f"status={status}", "\n".join(logs.output))
                self.assertNotIn(SENTINEL, "\n".join(logs.output))
                self.assertNotIn(SENTINEL, str(raised.exception))

    def test_missing_key_is_terminal_before_provider_initialization(self):
        self.settings.gemini_api_key = " "
        with patch.object(llm.genai, "configure") as configure, self.assertRaises(llm.ProviderAuthorizationError):
            llm._ensure_configured()
        configure.assert_not_called()


class CallerBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.settings = SimpleNamespace(jwt_secret_key=SECRET, jwt_expire_minutes=30)
        self.user = SimpleNamespace(id="synthetic-owner", name="Synthetic", email="test@example.org",
                                    role=SimpleNamespace(value="requester"))
        self.run = SimpleNamespace(user_id="other-owner", routed_to="reviewer")
        self.db = Mock()
        self.db.get.side_effect = lambda model, key: self.user if model is User else self.run if model is Run else None
        app = FastAPI()
        app.include_router(expenses.router)
        app.include_router(runs_routes.router)
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)
        p = patch.object(security, "get_settings", return_value=self.settings)
        p.start()
        self.addCleanup(p.stop)
        self.endpoints = [
            ("/expenses/suggest", {"description": "Synthetic training"}),
            ("/runs", {"message": "Synthetic start"}),
            ("/runs/other/messages", {"message": "Synthetic message"}),
            ("/runs/other/approval", {"approved": True}),
        ]

    def cookie(self, token=None):
        self.client.cookies.clear()
        if token is not None:
            self.client.cookies.set(security.SESSION_COOKIE_NAME, token)

    def test_missing_invalid_expired_or_incomplete_token_never_dispatches(self):
        now = datetime.now(timezone.utc)
        tokens = (None, "invalid", jwt.encode({"exp": now+timedelta(minutes=1)}, SECRET, algorithm="HS256"),
                  jwt.encode({"sub": self.user.id}, SECRET, algorithm="HS256"),
                  jwt.encode({"sub": self.user.id, "exp": now-timedelta(minutes=1)}, SECRET, algorithm="HS256"))
        with patch.object(expenses,"structured_call") as provider, patch.object(runs_routes,"graph") as graph:
            for token in tokens:
                self.cookie(token)
                for path, body in self.endpoints:
                    self.assertEqual(self.client.post(path,json=body).status_code,401)
            provider.assert_not_called()
            self.assertEqual(graph.mock_calls, [])

    def test_wrong_role_and_other_owner_never_dispatch(self):
        self.cookie(security.create_session_token(self.user.id,"requester"))
        with patch.object(expenses,"structured_call") as provider, patch.object(runs_routes,"graph") as graph:
            self.user.role.value="approver"  # trusted role is DB, not token claim
            for path,body in self.endpoints:
                self.assertEqual(self.client.post(path,json=body).status_code,403)
            provider.assert_not_called()
            self.assertEqual(graph.mock_calls, [])

    def test_provider_auth_failure_is_safe_503_not_caller_401(self):
        self.cookie(security.create_session_token(self.user.id,"requester"))
        with patch.object(expenses,"structured_call",side_effect=llm.ProviderAuthorizationError()) as provider:
            result=self.client.post("/expenses/suggest",json={"description":"Synthetic training"})
        self.assertEqual(result.status_code,503)
        self.assertIn("enter the details directly",result.json()["detail"])
        provider.assert_called_once()
