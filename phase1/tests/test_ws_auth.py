"""
The HUD socket (/ws) needs a good Origin and the per-run key; the browser link carries the key in its fragment.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_ws_auth.py
No real network, browser or microphone: the server is a TestClient (no lifespan), the Friday is the fake
from test_listening.py, and the browser launchers are fakes.
"""

import sys
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

sys.path.insert(0, str(Path(__file__).parent.parent))
import server   # noqa: E402
from test_listening import env   # noqa: F401,E402

TEST_KEY = "test-key-7f3a9c"


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setattr(server, "WS_TOKEN", TEST_KEY, raising=False)   # missing before the change: the test then fails on behaviour
    return TEST_KEY


@pytest.fixture
def friday(env, monkeypatch):
    """The real Friday with fakes (from test_listening), set as the server's friday for this test only."""
    monkeypatch.setattr(server, "friday", env.j)
    return env.j


@pytest.fixture
def client():
    return TestClient(server.app)   # no `with`: the lifespan (loops, browser) does not run


def good_origin():
    return f"http://localhost:{server.PORT}"


def connect(client, path, origin=None):
    headers = {"origin": origin} if origin is not None else {}
    return client.websocket_connect(path, headers=headers)


# ---------------------------------------------------------------------------
# Refused before the socket is accepted (code 1008)
# ---------------------------------------------------------------------------
def test_no_origin_with_the_right_key_is_refused(client, key, friday):
    with pytest.raises(WebSocketDisconnect) as info:
        with connect(client, f"/ws?key={TEST_KEY}"):
            pass
    assert info.value.code == 1008
    assert friday.clients == set()


def test_foreign_origin_with_the_right_key_is_refused(client, key, friday):
    with pytest.raises(WebSocketDisconnect) as info:
        with connect(client, f"/ws?key={TEST_KEY}", origin="https://evil.example"):
            pass
    assert info.value.code == 1008
    assert friday.clients == set()


def test_null_origin_with_the_right_key_is_refused(client, key, friday):
    with pytest.raises(WebSocketDisconnect) as info:
        with connect(client, f"/ws?key={TEST_KEY}", origin="null"):
            pass
    assert info.value.code == 1008
    assert friday.clients == set()


# ---------------------------------------------------------------------------
# Accepted by Origin, then closed with 4401 when the key is missing or wrong
# ---------------------------------------------------------------------------
def _expect_4401_without_message(client, path):
    with pytest.raises(WebSocketDisconnect) as info:
        with connect(client, path, origin=good_origin()) as ws:
            ws.receive_json()          # the first thing the server sends must be the close
    assert info.value.code == 4401


def test_good_origin_without_a_key_gets_4401_and_no_message(client, key, friday):
    _expect_4401_without_message(client, "/ws")
    assert friday.clients == set()


def test_good_origin_with_a_wrong_key_gets_4401_and_no_message(client, key, friday):
    _expect_4401_without_message(client, "/ws?key=wrong-key")
    assert friday.clients == set()


def test_good_origin_with_a_non_ascii_key_gets_4401_not_an_error(client, key, friday):
    _expect_4401_without_message(client, "/ws?key=%D0%BA%D0%BB%D1%8E%D1%87")   # "ключ"
    assert friday.clients == set()


# ---------------------------------------------------------------------------
# Accepted: good Origin and the right key
# ---------------------------------------------------------------------------
def test_good_origin_with_the_right_key_gets_hello_first(client, key, friday):
    with connect(client, f"/ws?key={TEST_KEY}", origin=good_origin()) as ws:
        first = ws.receive_json()
    assert first["type"] == "hello"


def test_127_0_0_1_origin_with_the_right_key_is_accepted(client, key, friday):
    with connect(client, f"/ws?key={TEST_KEY}", origin=f"http://127.0.0.1:{server.PORT}") as ws:
        assert ws.receive_json()["type"] == "hello"


# ---------------------------------------------------------------------------
# A refused client cannot answer a command
# ---------------------------------------------------------------------------
def test_refused_client_cannot_answer_a_command(client, key, friday):
    with pytest.raises(WebSocketDisconnect):
        with connect(client, "/ws?key=wrong-key", origin=good_origin()) as ws:
            ws.send_json({"type": "command_answer", "id": "x", "answer": "yes"})
            ws.receive_json()
    assert friday.clients == set()


# ---------------------------------------------------------------------------
# The HUD address and the page
# ---------------------------------------------------------------------------
def test_hud_url_carries_the_key_only_in_the_fragment(key, monkeypatch):
    monkeypatch.setattr(server, "PORT", 8765)
    url = server.hud_url()
    parts = urlsplit(url)
    assert parts.scheme == "http"
    assert parts.netloc == "localhost:8765"
    assert parts.path == "/"
    assert parts.query == ""
    assert parts.fragment == f"key={TEST_KEY}"
    assert parse_qs(parts.fragment) == {"key": [TEST_KEY]}


def test_hud_url_follows_a_changed_port(key, monkeypatch):
    monkeypatch.setattr(server, "PORT", 9123)
    assert urlsplit(server.hud_url()).netloc == "localhost:9123"


def test_get_root_page_does_not_contain_the_key(client, key):
    r = client.get("/")
    assert r.status_code == 200
    assert TEST_KEY not in r.text


# ---------------------------------------------------------------------------
# Startup opens hud_url() in both the logon and the normal path
# ---------------------------------------------------------------------------
class _LifeFriday:
    def __init__(self, logon_start):
        import threading
        import asyncio  # noqa: F401
        self.logon_start = logon_start
        self.loop = None
        self.greet_task = None
        self.tray_wanted = False      # no tray icon in this test (lifespan reads these two)
        self.tray = None
        self.quitting = threading.Event()
        self.brain = self
        self.chatgpt = self
        self.stopped = False

        async def idle():
            import asyncio
            await asyncio.sleep(3600)
        self._idle = idle
        for name in ("wake_loop", "announce_loop", "alert_loop", "ollama_loop", "sessions_loop", "sweep_loop", "mail_loop",
                     "calendar_sync_loop", "news_loop", "browsing_loop", "sync_loop"):
            setattr(self, name, idle)
        self.logon_greeting = idle

    def stop(self):
        self.stopped = True

    def _close_wake_mic(self):   # shutdown calls this once one-breath listening is merged
        pass


class _FakeTimer:
    started = []

    def __init__(self, interval, function):
        self.function = function

    def start(self):
        _FakeTimer.started.append(self.function)


async def _run_lifespan(friday, monkeypatch):
    monkeypatch.setattr(server, "friday", friday)
    async with server.lifespan(server.app):
        pass


@pytest.mark.parametrize("logon", [True, False])
def test_startup_opens_the_hud_url_with_the_key(logon, key, monkeypatch, capsys):
    import asyncio
    import webbrowser
    monkeypatch.setattr(server, "PORT", 8765)
    _FakeTimer.started = []
    monkeypatch.setattr(server.threading, "Timer", _FakeTimer)
    opened_chrome = []
    opened_default = []
    monkeypatch.setattr(server, "open_hud", lambda url, **kw: opened_chrome.append(url))
    monkeypatch.setattr(webbrowser, "open", lambda url: opened_default.append(url))
    friday = _LifeFriday(logon_start=logon)

    asyncio.run(_run_lifespan(friday, monkeypatch))
    for start in _FakeTimer.started:
        start()

    opened = opened_chrome if logon else opened_default
    assert opened == [server.hud_url()]
    assert f"#key={TEST_KEY}" in opened[0]
    assert f"#key={TEST_KEY}" in capsys.readouterr().out   # the console line shows the private link
