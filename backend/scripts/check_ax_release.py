"""Check the running AX production frontend/API against an expected Git commit."""
import argparse
import json
import re
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

ENDPOINTS = {
    "frontend": "https://agent-platform-sooty.vercel.app/release.json",
    "backend": "https://ax-platform-backend-vnv0.onrender.com/release.json",
    "backend via frontend proxy": "https://agent-platform-sooty.vercel.app/api/ax/release.json",
}
SHA = re.compile(r"[0-9a-f]{40}", re.IGNORECASE | re.ASCII)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def load_release(url):
    opener = build_opener(NoRedirect)
    with opener.open(Request(url, headers={"Accept": "application/json", "Cache-Control": "no-cache"}), timeout=65) as response:
        if response.status != 200:
            raise ValueError("Unexpected status")
        raw = response.read(4097)
        if len(raw) > 4096:
            raise ValueError("Unexpected response size")
        return json.loads(raw)


def check(expected, fetch=load_release):
    for component, url in ENDPOINTS.items():
        try:
            body = fetch(url)
            sha = body.get("revision") if isinstance(body, dict) and body.get("component") == component.split(" via ")[0] else None
            if not isinstance(sha, str) or not SHA.fullmatch(sha):
                yield component, "unverified (no valid release identity)", False
            elif sha.lower() != expected.lower():
                yield component, f"mismatch ({sha.lower()})", False
            else:
                yield component, f"match ({sha.lower()})", True
        except (ValueError, URLError, OSError):
            yield component, "unverified (release endpoint unavailable or malformed)", False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("expected_commit", help="Full 40-character Git commit expected on both deployments and the frontend proxy.")
    args = parser.parse_args()
    if not SHA.fullmatch(args.expected_commit):
        parser.error("expected_commit must be a full 40-character Git commit")
    results = list(check(args.expected_commit))
    for component, message, _ in results:
        print(f"{component}: {message}")
    return 0 if all(matched for _, _, matched in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
