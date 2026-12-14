"""
Public demo accounts (email on the demo domain) must never hold an admin
session: refused at login, on REST requests (so already-issued cookies stop
working), and on the WebSocket handshake (covered in test_ws_and_cors.py).

Run from backend/:
    venv/bin/python -m unittest discover -s tests -t . -v
"""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ["JWT_SECRET_KEY"] = "t" * 48
os.environ["DATABASE_URL"] = "postgresql://invalid:invalid@127.0.0.1:1/none"

from fastapi import HTTPException, Response  # noqa: E402

from app.core import deps, security  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.routes import auth  # noqa: E402

THROWAWAY_PASSWORD = "throwaway-test-pass-1"


def make_user(email: str, role: str):
    return SimpleNamespace(
        id="u1", name="Test", email=email, role=SimpleNamespace(value=role),
        password_hash=security.hash_password(THROWAWAY_PASSWORD),
    )


def make_settings() -> Settings:
    with mock.patch.dict(os.environ):
        for name in ("JWT_SECRET_KEY", "COOKIE_SECURE", "ALLOWED_ORIGINS"):
            os.environ.pop(name, None)
        return Settings(_env_file=None, jwt_secret_key="s" * 40)


class IsDemoAdminTests(unittest.TestCase):
    def test_only_demo_domain_admins_match(self):
        cases = {
            ("admin@acme-demo.com", "admin"): True,
            ("Admin@ACME-Demo.com", "admin"): True,
            ("boss@example.com", "admin"): False,
            ("requester@acme-demo.com", "requester"): False,
            ("approver@acme-demo.com", "approver"): False,
            ("admin@acme-demo.com.evil.net", "admin"): False,
            ("admin@notacme-demo.com", "admin"): False,
        }
        for (email, role), expected in cases.items():
            with self.subTest(email=email, role=role):
                self.assertEqual(deps.is_demo_admin(make_user(email, role)), expected)


class LoginAndSessionTests(unittest.TestCase):
    def setUp(self):
        self.settings = make_settings()
        for target in (
            mock.patch.object(auth, "get_settings", return_value=self.settings),
            mock.patch.object(security, "get_settings", return_value=self.settings),
        ):
            target.start()
            self.addCleanup(target.stop)

    def login(self, user):
        db = mock.MagicMock()
        db.query.return_value.filter_by.return_value.first.return_value = user
        body = auth.LoginRequest(email=user.email, password=THROWAWAY_PASSWORD)
        response = Response()
        result = auth.login(body, response, db)
        return result, response

    def test_demo_admin_login_refused_even_with_correct_password(self):
        with self.assertRaises(HTTPException) as ctx, self.assertLogs(auth.logger, level="WARNING"):
            self.login(make_user("admin@acme-demo.com", "admin"))
        self.assertEqual(ctx.exception.status_code, 401)
        self.assertEqual(ctx.exception.detail, "Incorrect email or password")

    def test_real_admin_and_demo_non_admin_can_log_in(self):
        for email, role in (("boss@example.com", "admin"), ("requester@acme-demo.com", "requester")):
            with self.subTest(email=email):
                result, response = self.login(make_user(email, role))
                self.assertEqual(result["role"], role)
                self.assertIn("session=", response.headers["set-cookie"])

    def test_existing_demo_admin_session_cookie_stops_working(self):
        user = make_user("admin@acme-demo.com", "admin")
        db = mock.MagicMock()
        db.get.return_value = user
        token = security.create_session_token(user.id, "admin")  # issued before the guard existed
        request = SimpleNamespace(cookies={security.SESSION_COOKIE_NAME: token})
        with self.assertRaises(HTTPException) as ctx:
            deps.get_current_user(request, db)
        self.assertEqual(ctx.exception.status_code, 401)

    def test_real_admin_session_still_works(self):
        user = make_user("boss@example.com", "admin")
        db = mock.MagicMock()
        db.get.return_value = user
        token = security.create_session_token(user.id, "admin")
        request = SimpleNamespace(cookies={security.SESSION_COOKIE_NAME: token})
        self.assertIs(deps.get_current_user(request, db), user)


if __name__ == "__main__":
    unittest.main()
