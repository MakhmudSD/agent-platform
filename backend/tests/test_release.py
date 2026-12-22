import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routes.release import router
from scripts.check_ax_release import ENDPOINTS, check, load_release

SHA = "ab" * 20


class ReleaseTests(TestCase):
    def test_public_backend_identity_and_platform_precedence(self):
        app = FastAPI()
        app.include_router(router)
        with TestClient(app) as client, patch.dict(os.environ, {"RENDER_GIT_COMMIT": SHA.upper(), "AX_RELEASE_SHA": "12" * 20}, clear=True):
            response = client.get("/release.json")
            self.assertEqual(response.json(), {"component": "backend", "revision": SHA})
            self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_missing_invalid_and_fallback_metadata(self):
        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)
        for env, expected in (({}, None), ({"AX_RELEASE_SHA": SHA}, SHA), ({"RENDER_GIT_COMMIT": "not a commit"}, None)):
            with self.subTest(env=env), patch.dict(os.environ, env, clear=True):
                self.assertEqual(client.get("/release.json").json(), {"component": "backend", "revision": expected})

    def test_both_releases_must_match(self):
        def fixture(url):
            kind = "frontend" if url == ENDPOINTS["frontend"] else "backend"
            return {"component": kind, "revision": SHA}
        self.assertTrue(all(result for _, _, result in check(SHA, fixture)))
        self.assertTrue(all(not result for _, _, result in check("12" * 20, fixture)))

    def test_misrouted_or_unreachable_is_not_verified(self):
        def fixture(url):
            if url == ENDPOINTS["frontend"]:
                return {"component": "backend", "revision": SHA}
            raise URLError("fixture unavailable")
        results = list(check(SHA, fixture))
        self.assertEqual([matched for _, _, matched in results], [False, False, False])
        self.assertIn("unavailable", results[1][1])


    def test_transport_reads_json_rejects_html_and_never_follows_redirects(self):
        hits = []

        class Fixture(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                hits.append(self.path)
                if self.path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", "/must-not-be-reached")
                    self.end_headers()
                    return
                self.send_response(200)
                if self.path == "/html":
                    self.send_header("Content-Type", "text/html")
                    body = b"<html>Service starting</html>"
                else:
                    self.send_header("Content-Type", "application/json")
                    body = json.dumps({"component": "backend", "revision": SHA}).encode()
                self.end_headers()
                self.wfile.write(body)

        with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
            thread.start()
            try:
                origin = f"http://127.0.0.1:{server.server_port}"
                with patch.dict(os.environ, {"no_proxy": "127.0.0.1"}):
                    self.assertEqual(load_release(origin + "/json"), {"component": "backend", "revision": SHA})
                    with self.assertRaises(HTTPError) as redirect:
                        load_release(origin + "/redirect")
                    self.assertEqual(redirect.exception.code, 302)
                    redirect.exception.close()
                    with self.assertRaises(json.JSONDecodeError):
                        load_release(origin + "/html")
                self.assertEqual(hits, ["/json", "/redirect", "/html"])
            finally:
                server.shutdown()
                thread.join(timeout=2)
