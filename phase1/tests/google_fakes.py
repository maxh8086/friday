"""
Fakes for the Google tests (test_google_auth.py, test_calendar_read.py, test_mail.py, test_google_server.py).

google_auth.request is replaced by a FakeGoogle that answers from a table of routes and records every call.
A call that matches no route fails the test. The client and sign-in values are invented (example.com only).
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import google_auth   # noqa: E402

CLIENT = {"installed": {"client_id": "test-client.example.com", "client_secret": "test-secret-123"}}
REFRESH_TOKEN = "rt-test-refresh"


def json_reply(obj, status=200):
    return status, json.dumps(obj).encode("utf-8")


class FakeGoogle:
    def __init__(self):
        self.calls = []        # (method, url, headers, body)
        self.routes = []       # (url prefix, responder(method, url, headers, body) -> (status, bytes))

    def route(self, prefix, responder):
        self.routes.append((prefix, responder))

    def __call__(self, method, url, headers, body=None, timeout=20):
        self.calls.append((method, url, headers, body))
        for prefix, responder in self.routes:
            if url.startswith(prefix):
                return responder(method, url, headers, body)
        raise AssertionError(f"unexpected Google call: {method} {url}")

    def gets(self, prefix=""):
        return [c for c in self.calls if c[0] == "GET" and c[1].startswith(prefix)]

    def posts(self):
        return [c for c in self.calls if c[0] == "POST"]


def install(monkeypatch, scope=None, access="at-test"):
    """Replace google_auth.request with a FakeGoogle that grants the given scope and answers the token URL."""
    fake = FakeGoogle()
    granted = " ".join(google_auth.SCOPES) if scope is None else scope
    fake.route(google_auth.TOKEN_URL, lambda m, u, h, b: json_reply(
        {"access_token": access, "expires_in": 3600, "scope": granted, "refresh_token": REFRESH_TOKEN}))
    monkeypatch.setattr(google_auth, "request", fake)
    monkeypatch.setattr(google_auth, "RETRY_WAITS", (0, 0, 0))   # a retry never sleeps in a test
    return fake


def connect(scopes=True):
    """A client imported and a sign-in saved, in the temporary google folder (conftest redirects the paths).
    scopes=False saves a sign-in from before mail could be changed (no "scopes" list): it can read, not change."""
    google_auth.CLIENT_JSON.parent.mkdir(parents=True, exist_ok=True)
    google_auth.CLIENT_JSON.write_text(json.dumps(CLIENT), encoding="utf-8")
    google_auth.load_client()
    token = {"refresh_token": REFRESH_TOKEN}
    if scopes:
        token["scopes"] = list(google_auth.SCOPES)
    google_auth._write_protected(google_auth.TOKEN_FILE, json.dumps(token).encode())
