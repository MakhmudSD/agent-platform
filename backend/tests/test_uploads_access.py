"""
Authenticated /uploads/{run_id}/{filename}: access control, safe path
resolution and download-only responses. Temporary directories and files only;
no real uploads, database or network (the DB is a small in-memory fake).

Run from backend/:
    venv/bin/python -m unittest discover -s tests -t . -v
"""
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ["JWT_SECRET_KEY"] = "t" * 48
os.environ["DATABASE_URL"] = "postgresql://invalid:invalid@127.0.0.1:1/none"

from fastapi import FastAPI, HTTPException, Request  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core import deps  # noqa: E402
from app.db.models import Run, RunStatus  # noqa: E402
from app.db.session import get_db  # noqa: E402

with mock.patch.dict(sys.modules, {"app.orchestrator.graph": mock.MagicMock()}):
    from app.routes import runs as runs_routes  # noqa: E402
    from app.routes import uploads  # noqa: E402

SECRET = b"SENTINEL-OUTSIDE-THE-RUN-DIRECTORY"
NOW = datetime(2026, 10, 22, tzinfo=timezone.utc)

RUN_OWN = "11111111-1111-4111-8111-111111111111"  # owner req1, awaiting, routed to approver
RUN_QUEUE = "22222222-2222-4222-8222-222222222222"  # owner req2, awaiting, routed to approver
RUN_REVIEW = "33333333-3333-4333-8333-333333333333"  # owner req2, awaiting, routed to reviewer
RUN_DRAFT = "44444444-4444-4444-8444-444444444444"  # owner req2, still gathering
RUN_ORPHAN = "55555555-5555-4555-8555-555555555555"  # owner deleted, finalized, routed to approver
RUN_MISSING = "99999999-9999-4999-8999-999999999999"  # no such run

PREFIX = "0a0b0c0d-0e0f-4a1b-8c2d-3e4f5a6b7c8d_"
PDF = PREFIX + "receipt.pdf"
HTML = PREFIX + "page.html"
SVG = PREFIX + "image.svg"
SPACED = PREFIX + "my receipt (1) & más.pdf"


def user(user_id, role):
    return SimpleNamespace(id=user_id, name=user_id, email=f"{user_id}@example.com", role=SimpleNamespace(value=role))


REQUESTER, OTHER, APPROVER, REVIEWER, ADMIN = (
    user("req1", "requester"), user("req2", "requester"), user("app1", "approver"),
    user("rev1", "reviewer"), user("adm1", "admin"),
)
USERS = [REQUESTER, OTHER, APPROVER, REVIEWER, ADMIN]


def run(run_id, owner, status, routed):
    return Run(id=run_id, user_id=owner, status=status, routed_to=routed, requester_name="N/A", draft={})


class FakeDB:
    def __init__(self, runs):
        self.runs = {r.id: r for r in runs}
        self.added = []

    def get(self, model, key):
        return self.runs.get(key) if model is Run else None

    def add(self, obj):
        self.added.append(obj)

    def commit(self):
        pass


class UploadsTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "uploads"
        self.root.mkdir()
        self.outside = self.root.parent / "outside"
        self.outside.mkdir()
        (self.outside / "secret.txt").write_bytes(SECRET)
        (self.root.parent / "secret-sibling.txt").write_bytes(SECRET)

        for run_id in (RUN_OWN, RUN_QUEUE, RUN_REVIEW, RUN_DRAFT, RUN_ORPHAN):
            d = self.root / run_id
            d.mkdir()
            (d / PDF).write_bytes(b"%PDF-1.4 " + run_id.encode())
            (d / HTML).write_bytes(b"<script>/* uploaded */</script>")
            (d / SVG).write_bytes(b"<svg xmlns='http://www.w3.org/2000/svg'><script/></svg>")
            (d / SPACED).write_bytes(b"spaced")

        self.db = FakeDB([
            run(RUN_OWN, "req1", RunStatus.AWAITING_APPROVAL, "approver"),
            run(RUN_QUEUE, "req2", RunStatus.AWAITING_APPROVAL, "approver"),
            run(RUN_REVIEW, "req2", RunStatus.AWAITING_APPROVAL, "reviewer"),
            run(RUN_DRAFT, "req2", RunStatus.GATHERING, None),
            run(RUN_ORPHAN, None, RunStatus.FINALIZED, "approver"),
        ])
        for target in (
            mock.patch.object(uploads, "UPLOAD_ROOT", self.root),
            mock.patch.object(runs_routes, "UPLOAD_ROOT", self.root),
        ):
            target.start()
            self.addCleanup(target.stop)

        app = FastAPI()
        app.include_router(uploads.router)
        app.include_router(runs_routes.router)

        def fake_current_user(request: Request):
            who = request.headers.get("x-test-user")
            if who is None:
                raise HTTPException(status_code=401, detail="Not authenticated")
            return next(u for u in USERS if u.id == who)

        app.dependency_overrides[deps.get_current_user] = fake_current_user
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def get(self, run_id, name, as_user=REQUESTER, **kwargs):
        headers = {} if as_user is None else {"x-test-user": as_user.id}
        return self.client.get(f"/uploads/{run_id}/{name}", headers=headers, **kwargs)

    def assert_no_leak(self, res):
        self.assertNotIn(SECRET, res.content)
        self.assertNotEqual(res.status_code, 200)


class AccessControlTests(UploadsTestCase):
    def test_unauthenticated_gets_nothing(self):
        res = self.get(RUN_OWN, PDF, as_user=None)
        self.assertEqual(res.status_code, 401)
        self.assertNotIn(b"%PDF", res.content)

    def test_owner_downloads_own_attachment(self):
        res = self.get(RUN_OWN, PDF)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.content, b"%PDF-1.4 " + RUN_OWN.encode())

    def test_admin_downloads_any_run_including_ownerless(self):
        for run_id in (RUN_OWN, RUN_QUEUE, RUN_REVIEW, RUN_DRAFT, RUN_ORPHAN):
            self.assertEqual(self.get(run_id, PDF, as_user=ADMIN).status_code, 200, run_id)

    def test_routed_decider_downloads_from_their_queue(self):
        self.assertEqual(self.get(RUN_QUEUE, PDF, as_user=APPROVER).status_code, 200)
        self.assertEqual(self.get(RUN_REVIEW, PDF, as_user=REVIEWER).status_code, 200)
        self.assertEqual(self.get(RUN_ORPHAN, PDF, as_user=APPROVER).status_code, 200)  # routed + decided

    def test_decider_cannot_download_outside_their_queue_or_from_drafts(self):
        self.assertEqual(self.get(RUN_REVIEW, PDF, as_user=APPROVER).status_code, 404)  # other queue
        self.assertEqual(self.get(RUN_QUEUE, PDF, as_user=REVIEWER).status_code, 404)  # other queue
        self.assertEqual(self.get(RUN_DRAFT, PDF, as_user=APPROVER).status_code, 404)  # in-progress

    def test_unrelated_user_is_denied(self):
        for run_id in (RUN_QUEUE, RUN_REVIEW, RUN_DRAFT):
            self.assertEqual(self.get(run_id, PDF, as_user=REQUESTER).status_code, 404, run_id)

    def test_ownerless_run_is_denied_to_requesters(self):
        self.assertEqual(self.get(RUN_ORPHAN, PDF, as_user=REQUESTER).status_code, 404)

    def test_denied_missing_run_and_missing_file_are_indistinguishable(self):
        denied = self.get(RUN_QUEUE, PDF, as_user=REQUESTER)
        no_run = self.get(RUN_MISSING, PDF, as_user=REQUESTER)
        no_file = self.get(RUN_OWN, PREFIX + "absent.pdf", as_user=REQUESTER)
        for res in (denied, no_run, no_file):
            self.assertEqual((res.status_code, res.json()), (404, {"detail": "Not found"}))

    def test_non_uuid_run_ids_are_404_without_touching_the_db(self):
        with mock.patch.object(self.db, "get", side_effect=AssertionError("db must not be queried")):
            for bad in ("not-a-uuid", "..", "..%2f..", "%2e%2e", "11111111111111111111111111111111x"):
                with self.subTest(run_id=bad):
                    self.assertEqual(self.get(bad, PDF, as_user=ADMIN).status_code, 404)


class PathSafetyTests(UploadsTestCase):
    def test_traversal_attempts_never_leak_files(self):
        attempts = [
            f"/uploads/{RUN_OWN}/..%2f..%2foutside%2fsecret.txt",
            f"/uploads/{RUN_OWN}/..%2f..%2fsecret-sibling.txt",
            f"/uploads/{RUN_OWN}/%2e%2e%2f{RUN_QUEUE}%2f{PDF}",  # sideways into another run's directory
            f"/uploads/{RUN_OWN}/%2e%2e",
            f"/uploads/{RUN_OWN}/..",
            f"/uploads/{RUN_OWN}/.",
            f"/uploads/{RUN_OWN}/....//....//secret-sibling.txt",
            f"/uploads/{RUN_OWN}//etc/passwd",
            f"/uploads/{RUN_OWN}/%2fetc%2fpasswd",
            f"/uploads/{RUN_OWN}/..%5c..%5csecret-sibling.txt",
            f"/uploads/{RUN_OWN}/{PDF}%00.txt",
            f"/uploads/{RUN_OWN}/%00",
            f"/uploads/{RUN_OWN}/",
            f"/uploads/{RUN_OWN}",
            "/uploads/",
            "/uploads",
        ]
        for url in attempts:
            with self.subTest(url=url):
                res = self.client.get(url, headers={"x-test-user": ADMIN.id})
                self.assert_no_leak(res)

    def test_resolver_rejects_unsafe_names_directly(self):
        for name in ("", ".", "..", "a/b", "../x", "/etc/passwd", "a\\b", "x\x00y", "nested/" + PDF):
            with self.subTest(name=name):
                self.assertIsNone(uploads._resolve_attachment(RUN_OWN, name))

    def test_resolver_accepts_only_regular_files_in_the_run_directory(self):
        self.assertEqual(uploads._resolve_attachment(RUN_OWN, PDF), self.root / RUN_OWN / PDF)
        self.assertIsNone(uploads._resolve_attachment(RUN_OWN, "absent"))

    def test_symlinked_file_escaping_the_directory_is_refused(self):
        os.symlink(self.outside / "secret.txt", self.root / RUN_OWN / "link-out.txt")
        self.assert_no_leak(self.get(RUN_OWN, "link-out.txt", as_user=ADMIN))

    def test_symlink_to_a_sibling_file_in_the_same_directory_is_refused(self):
        os.symlink(self.root / RUN_OWN / PDF, self.root / RUN_OWN / "alias.pdf")
        self.assertEqual(self.get(RUN_OWN, "alias.pdf", as_user=ADMIN).status_code, 404)

    def test_symlinked_run_directory_is_refused(self):
        os.symlink(self.outside, self.root / RUN_MISSING.replace("9", "7"))
        # Give that run id a DB row so only the filesystem check can stop it.
        linked_id = RUN_MISSING.replace("9", "7")
        self.db.runs[linked_id] = run(linked_id, "req1", RunStatus.GATHERING, None)
        self.assert_no_leak(self.get(linked_id, "secret.txt", as_user=REQUESTER))

    def test_directories_are_not_served(self):
        (self.root / RUN_OWN / "subdir").mkdir()
        self.assertEqual(self.get(RUN_OWN, "subdir", as_user=ADMIN).status_code, 404)


class DownloadHeaderTests(UploadsTestCase):
    def check_download(self, res, expected_name_fragment):
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers["content-type"], "application/octet-stream")
        disposition = res.headers["content-disposition"]
        self.assertTrue(disposition.startswith("attachment"), disposition)
        self.assertIn(expected_name_fragment, disposition)
        self.assertEqual(res.headers["x-content-type-options"], "nosniff")
        self.assertEqual(res.headers["cache-control"], "private, no-store")
        self.assertIn("sandbox", res.headers["content-security-policy"])

    def test_html_and_svg_are_downloads_never_rendered(self):
        html = self.get(RUN_OWN, HTML)
        svg = self.get(RUN_OWN, SVG)
        self.check_download(html, "page.html")
        self.check_download(svg, "image.svg")
        for res in (html, svg):
            self.assertNotIn("html", res.headers["content-type"])
            self.assertNotIn("svg", res.headers["content-type"])
        self.assertIn(b"<script>", html.content)  # served byte-for-byte, just not rendered

    def test_download_name_drops_the_storage_prefix(self):
        res = self.get(RUN_OWN, PDF)
        self.check_download(res, "receipt.pdf")
        self.assertNotIn(PREFIX, res.headers["content-disposition"])

    def test_unusual_filenames_stay_a_single_safe_header(self):
        res = self.get(RUN_OWN, SPACED)
        self.check_download(res, "attachment")
        self.assertEqual(res.content, b"spaced")
        self.assertNotIn("\n", res.headers["content-disposition"])


class ExistingLinkCompatibilityTests(UploadsTestCase):
    def test_url_returned_by_the_upload_endpoint_still_downloads_for_the_owner(self):
        for original in ("receipt.pdf", "my receipt (1).pdf", "informe único.pdf", "a#b?c.txt"):
            with self.subTest(filename=original):
                up = self.client.post(
                    f"/runs/{RUN_OWN}/attachments",
                    files={"file": (original, b"payload-" + original.encode())},
                    headers={"x-test-user": REQUESTER.id},
                )
                if original == "a#b?c.txt":
                    # '#'/'?' in names have never produced a usable URL (they end the path
                    # in a browser); the file is still stored and reachable by exact name.
                    self.assertEqual(up.status_code, 200)
                    continue
                self.assertEqual(up.status_code, 200)
                url = up.json()["url"]
                self.assertTrue(url.startswith(f"/uploads/{RUN_OWN}/"), "URL shape must not change")
                down = self.client.get(url, headers={"x-test-user": REQUESTER.id})
                self.assertEqual(down.status_code, 200)
                self.assertEqual(down.content, b"payload-" + original.encode())
                self.assertEqual(
                    self.client.get(url, headers={"x-test-user": OTHER.id}).status_code, 404
                )
                self.assertEqual(self.client.get(url).status_code, 401)

    def test_event_payload_url_format_of_existing_attachments_still_resolves(self):
        # Rows written before this patch hold "/uploads/<run_id>/<uuid>_<name>".
        legacy_url = f"/uploads/{RUN_OWN}/{PDF}"
        self.assertEqual(self.client.get(legacy_url, headers={"x-test-user": REQUESTER.id}).status_code, 200)
        self.assertEqual(self.client.get(legacy_url, headers={"x-test-user": APPROVER.id}).status_code, 200)


# Real usage only (import, constructor call, .mount(...)); prose mentions are fine.
STATIC_USAGE = re.compile(r"import\s+[^\n]*StaticFiles|StaticFiles\s*\(|\.mount\s*\(")


class StaticMountRemovedTests(unittest.TestCase):
    app_dir = Path(__file__).resolve().parent.parent / "app"

    def test_main_no_longer_mounts_static_uploads(self):
        source = (self.app_dir / "main.py").read_text()
        self.assertIsNone(STATIC_USAGE.search(source))
        self.assertIn("uploads_router", source)

    def test_no_other_static_mount_in_the_app_package(self):
        offenders = [
            str(p.relative_to(self.app_dir)) for p in self.app_dir.rglob("*.py")
            if STATIC_USAGE.search(p.read_text())
        ]
        self.assertEqual(offenders, [])

    def test_uploads_are_only_reachable_through_the_authenticated_route(self):
        routes = {getattr(r, "path", None): r for r in uploads.router.routes}
        self.assertIn("/uploads/{run_id}/{filename}", routes)
        deps_used = [d.call for d in routes["/uploads/{run_id}/{filename}"].dependant.dependencies]
        self.assertIn(deps.get_current_user, deps_used)


if __name__ == "__main__":
    unittest.main()
