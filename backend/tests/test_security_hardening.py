"""
Config, cookie, CORS and seed hardening checks. No database or network needed.

Run from backend/:
    venv/bin/python -m unittest discover -s tests -t .
"""
import contextlib
import io
import os
import unittest
from types import SimpleNamespace
from unittest import mock

# app.db.session builds an engine at import time via get_settings(), which now
# validates JWT_SECRET_KEY. Throwaway value, only used by this test process.
os.environ["JWT_SECRET_KEY"] = "t" * 48
# Guard: nothing in these tests may reach a real database.
os.environ["DATABASE_URL"] = "postgresql://invalid:invalid@127.0.0.1:1/none"

from fastapi import Response  # noqa: E402

from app.core.config import (  # noqa: E402
    ConfigError,
    CORS_ALLOW_HEADERS,
    CORS_ALLOW_METHODS,
    Settings,
    parse_allowed_origins,
    validate_settings,
)

STRONG_SECRET = "s" * 40
CONFIG_ENV_VARS = ("JWT_SECRET_KEY", "COOKIE_SECURE", "ALLOWED_ORIGINS", "DEMO_ACCOUNT_PASSWORD")


def make_settings(**overrides) -> Settings:
    # _env_file=None and a scrubbed environment so a developer's local .env
    # cannot leak into the assertions.
    with mock.patch.dict(os.environ):
        for name in CONFIG_ENV_VARS:
            os.environ.pop(name, None)
        return Settings(_env_file=None, **overrides)


class JwtSecretValidationTests(unittest.TestCase):
    def test_missing_secret_fails_with_clear_message(self):
        with self.assertRaisesRegex(ConfigError, "JWT_SECRET_KEY is not set"):
            validate_settings(make_settings())

    def test_whitespace_only_secret_is_missing(self):
        with self.assertRaisesRegex(ConfigError, "not set"):
            validate_settings(make_settings(jwt_secret_key="   "))

    def test_short_secret_rejected_without_echoing_it(self):
        short = "abc123-short"
        with self.assertRaises(ConfigError) as ctx:
            validate_settings(make_settings(jwt_secret_key=short))
        self.assertIn("at least 32", str(ctx.exception))
        self.assertNotIn(short, str(ctx.exception))

    def test_previous_placeholder_default_rejected(self):
        # Built from parts so the old value is not re-committed in a new file.
        old_default = "dev-insecure-secret-" + "change-in-production"
        with self.assertRaisesRegex(ConfigError, "known placeholder"):
            validate_settings(make_settings(jwt_secret_key=old_default))

    def test_strong_secret_accepted(self):
        validate_settings(make_settings(jwt_secret_key=STRONG_SECRET))

    def test_no_default_secret_in_settings(self):
        self.assertEqual(make_settings().jwt_secret_key, "")


class CorsOriginTests(unittest.TestCase):
    def check(self, origins: str):
        validate_settings(make_settings(jwt_secret_key=STRONG_SECRET, allowed_origins=origins))

    def test_default_is_empty_allowlist(self):
        self.assertEqual(parse_allowed_origins(make_settings().allowed_origins), [])

    def test_explicit_origins_accepted_and_trimmed(self):
        self.check("https://app.example.com, http://localhost:3000")
        self.assertEqual(
            parse_allowed_origins("https://a.example.com , http://localhost:3000,"),
            ["https://a.example.com", "http://localhost:3000"],
        )

    def test_wildcard_rejected(self):
        for bad in ("*", "https://*.example.com", "https://app.example.com,*"):
            with self.subTest(origin=bad), self.assertRaises(ConfigError):
                self.check(bad)

    def test_path_trailing_slash_and_scheme_less_rejected(self):
        for bad in ("https://app.example.com/", "https://app.example.com/x", "app.example.com"):
            with self.subTest(origin=bad), self.assertRaises(ConfigError):
                self.check(bad)

    def test_methods_and_headers_are_explicit(self):
        # app.main is not imported here: it opens a DB pool at import time.
        self.assertNotIn("*", CORS_ALLOW_METHODS)
        self.assertNotIn("*", CORS_ALLOW_HEADERS)


class CookieTests(unittest.TestCase):
    def session_cookie_header(self, **settings_overrides) -> str:
        from app.routes import auth

        settings = make_settings(jwt_secret_key=STRONG_SECRET, **settings_overrides)
        user = SimpleNamespace(id="u1", role=SimpleNamespace(value="requester"))
        response = Response()
        with mock.patch.object(auth, "get_settings", return_value=settings), mock.patch(
            "app.core.security.get_settings", return_value=settings
        ):
            auth._set_session_cookie(response, user)
        return response.headers["set-cookie"].lower()

    def test_cookie_secure_by_default(self):
        self.assertTrue(make_settings().cookie_secure)
        header = self.session_cookie_header()
        self.assertIn("secure", header)
        self.assertIn("httponly", header)
        self.assertIn("samesite=none", header)

    def test_local_dev_can_opt_out(self):
        header = self.session_cookie_header(cookie_secure=False)
        self.assertNotIn("secure", header)
        self.assertIn("httponly", header)
        self.assertIn("samesite=lax", header)


class DemoSeedTests(unittest.TestCase):
    def run_seed(self, password: str):
        from app.data import seed

        db = mock.MagicMock()
        db.query.return_value.filter_by.return_value.first.return_value = None
        settings = SimpleNamespace(demo_account_password=password)
        out = io.StringIO()
        with mock.patch.object(seed, "get_settings", return_value=settings), contextlib.redirect_stdout(out):
            seed._seed_demo_accounts(db)
        return db, out.getvalue()

    def test_no_password_creates_no_accounts(self):
        db, out = self.run_seed("")
        db.add.assert_not_called()
        self.assertIn("skipping", out)

    def test_trivial_password_rejected_without_echo(self):
        trivial = "short-pw"
        with self.assertRaises(SystemExit) as ctx:
            self.run_seed(trivial)
        self.assertNotIn(trivial, str(ctx.exception))

    def test_strong_password_creates_accounts_and_prints_no_credentials(self):
        password = "a-long-demo-pass-" + "x1"
        db, out = self.run_seed(password)
        self.assertEqual(db.add.call_count, 3)
        self.assertNotIn(password, out)
        self.assertNotIn("@", out)
        for call in db.add.call_args_list:
            self.assertNotEqual(call.args[0].password_hash, password)

    def test_no_demo_admin_is_seeded(self):
        from app.data import seed

        self.assertNotIn("admin", [a["role"].value for a in seed.DEMO_ACCOUNTS])

    def test_source_has_no_hardcoded_demo_password(self):
        from app.data import seed

        self.assertTrue(all("password" not in a for a in seed.DEMO_ACCOUNTS))


if __name__ == "__main__":
    unittest.main()
