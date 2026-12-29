"""
Google sign-in (google_auth.py): the Windows protection of the stored files, the client import, the PKCE sign-in on a
loopback server, token refresh and the API wrapper. No network: google_auth.request is a fake (google_fakes.py), and
the browser is a fake that only records the address. The sign-in callback is a real loopback request from the test.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_google_auth.py
"""

import base64
import hashlib
import json
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import google_auth   # noqa: E402
from google_fakes import CLIENT, REFRESH_TOKEN, FakeGoogle, install, json_reply, connect   # noqa: E402

NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))
REAL_REQUEST = google_auth.request   # conftest swaps it out for each test; this is the real one
MISSING = "Google did not grant every permission. Connect again and tick all the boxes."


def hit(redirect_uri, **params):
    """The browser's answer: a GET to the loopback address. Returns (status, body text)."""
    url = redirect_uri + "/?" + urllib.parse.urlencode(params)
    try:
        with NO_PROXY.open(url, timeout=5) as reply:
            return reply.status, reply.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8")


def start(on_done=None):
    """Start a sign-in with a fake browser; returns (auth url, list of on_done calls, Event set by on_done)."""
    opened, results, done = [], [], threading.Event()

    def record(ok, message):
        results.append((ok, message))
        done.set()

    google_auth.start_sign_in(opened.append, on_done or record)
    return opened[-1], results, done


def auth_params(url):
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))


# ---------------------------------------------------------------------------
# Storage: Windows protection, and what is on disk
# ---------------------------------------------------------------------------
def test_dpapi_round_trip_and_the_blob_is_not_the_plain_text():
    blob = google_auth.protect(b"a secret value")
    assert blob != b"a secret value" and b"a secret value" not in blob
    assert google_auth.unprotect(blob) == b"a secret value"


def test_stored_files_do_not_hold_the_client_secret_or_the_refresh_token(monkeypatch):
    install(monkeypatch)
    connect()
    files = [google_auth.CLIENT_FILE, google_auth.TOKEN_FILE]
    for path in files:
        assert path.exists()
        data = path.read_bytes()
        assert b"test-secret-123" not in data and REFRESH_TOKEN.encode() not in data
    assert google_auth.load_client()["client_secret"] == "test-secret-123"


def test_an_undecryptable_token_file_counts_as_signed_out(monkeypatch):
    install(monkeypatch)
    connect()
    google_auth.TOKEN_FILE.write_bytes(b"not protected by this user")
    assert google_auth.status() == "signed_out"


# ---------------------------------------------------------------------------
# Client import
# ---------------------------------------------------------------------------
def test_a_plain_client_file_is_imported_and_then_removed():
    google_auth.CLIENT_JSON.parent.mkdir(parents=True, exist_ok=True)
    google_auth.CLIENT_JSON.write_text(json.dumps(CLIENT), encoding="utf-8")
    client = google_auth.load_client()
    assert client["client_id"] == "test-client.example.com"
    assert not google_auth.CLIENT_JSON.exists() and google_auth.CLIENT_FILE.exists()


def test_a_bad_client_file_is_left_in_place_and_an_imported_client_keeps_working():
    google_auth.CLIENT_JSON.parent.mkdir(parents=True, exist_ok=True)
    google_auth.CLIENT_JSON.write_text(json.dumps(CLIENT), encoding="utf-8")
    assert google_auth.load_client()["client_id"] == "test-client.example.com"
    google_auth.CLIENT_JSON.write_text("{not json", encoding="utf-8")
    assert google_auth.load_client()["client_id"] == "test-client.example.com"
    assert google_auth.CLIENT_JSON.exists()
    google_auth.CLIENT_JSON.write_text(json.dumps({"web": {"client_id": "x"}}), encoding="utf-8")
    assert google_auth.load_client()["client_id"] == "test-client.example.com"
    assert google_auth.CLIENT_JSON.exists()


def test_a_new_client_file_drops_the_old_sign_in(monkeypatch):
    install(monkeypatch)
    connect()
    assert google_auth.status() == "connected"
    google_auth.CLIENT_JSON.write_text(json.dumps({"installed": {"client_id": "other.example.com"}}), encoding="utf-8")
    assert google_auth.load_client()["client_id"] == "other.example.com"
    assert not google_auth.TOKEN_FILE.exists()
    assert google_auth.status() == "signed_out"


def test_the_client_file_addresses_are_ignored():
    google_auth.CLIENT_JSON.parent.mkdir(parents=True, exist_ok=True)
    google_auth.CLIENT_JSON.write_text(json.dumps({"installed": {
        "client_id": "test-client.example.com", "auth_uri": "https://evil.example.com/auth",
        "token_uri": "https://evil.example.com/token"}}), encoding="utf-8")
    client = google_auth.load_client()
    assert "token_uri" not in client and "auth_uri" not in client
    assert not any("evil" in str(value) for value in client.values())


def test_status_values(monkeypatch):
    assert google_auth.status() == "not_set_up"
    install(monkeypatch)
    google_auth.CLIENT_JSON.parent.mkdir(parents=True, exist_ok=True)
    google_auth.CLIENT_JSON.write_text(json.dumps(CLIENT), encoding="utf-8")
    assert google_auth.status() == "signed_out"
    connect()
    assert google_auth.status() == "connected"


# ---------------------------------------------------------------------------
# Sign-in: PKCE, state, errors, scopes, time-out
# ---------------------------------------------------------------------------
@pytest.fixture
def client_only(monkeypatch):
    """A client imported, no sign-in yet."""
    fake = install(monkeypatch)
    google_auth.CLIENT_JSON.parent.mkdir(parents=True, exist_ok=True)
    google_auth.CLIENT_JSON.write_text(json.dumps(CLIENT), encoding="utf-8")
    google_auth.load_client()
    return fake


@pytest.fixture
def client_ready(monkeypatch):
    fake = install(monkeypatch)
    connect()
    return fake


def test_sign_in_sends_pkce_and_saves_the_refresh_token(client_ready, capsys, caplog):
    url, results, done = start()
    params = auth_params(url)
    assert url.startswith(google_auth.AUTH_URL + "?")
    assert params["client_id"] == "test-client.example.com"
    assert params["redirect_uri"].startswith("http://127.0.0.1:")
    assert params["response_type"] == "code" and params["access_type"] == "offline"
    assert params["prompt"] == "consent" and params["code_challenge_method"] == "S256"
    assert set(params["scope"].split()) == set(google_auth.SCOPES)
    status, body = hit(params["redirect_uri"], state=params["state"], code="SENTINEL-CODE-555")
    assert status == 200 and "SENTINEL-CODE" not in body
    assert done.wait(5) and results == [(True, "Connected to Google.")]
    post = client_ready.posts()[-1]
    form = dict(urllib.parse.parse_qsl(post[3].decode("utf-8")))
    assert post[1] == google_auth.TOKEN_URL
    assert form["code"] == "SENTINEL-CODE-555" and form["grant_type"] == "authorization_code"
    expected = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode("ascii")).digest())
    assert params["code_challenge"] == expected.rstrip(b"=").decode("ascii")
    assert google_auth.status() == "connected"
    captured = capsys.readouterr()
    assert "SENTINEL-CODE" not in captured.out + captured.err and "SENTINEL-CODE" not in caplog.text


def test_a_wrong_or_missing_state_is_refused_and_the_wait_goes_on(client_ready):
    url, results, done = start()
    params = auth_params(url)
    assert hit(params["redirect_uri"], state="wrong", code="x")[0] == 400
    assert hit(params["redirect_uri"], code="x")[0] == 400
    assert not done.is_set() and results == []
    assert hit(params["redirect_uri"], state=params["state"], code="good")[0] == 200
    assert done.wait(5) and results[0][0] is True


def test_a_wrong_host_or_path_is_refused(client_only):
    url, results, done = start()
    params = auth_params(url)
    request = urllib.request.Request(params["redirect_uri"] + "/?state=" + params["state"],
                                     headers={"Host": "evil.example.com"})
    with pytest.raises(urllib.error.HTTPError) as info:
        NO_PROXY.open(request, timeout=5)
    assert info.value.code == 403
    assert hit(params["redirect_uri"] + "/elsewhere", state=params["state"], code="x")[0] == 404
    assert not done.is_set()


def test_an_error_from_google_fails_the_sign_in_and_saves_nothing(client_only):
    url, results, done = start()
    params = auth_params(url)
    assert hit(params["redirect_uri"], state=params["state"], error="access_denied")[0] == 200
    assert done.wait(5) and results[0][0] is False
    assert not google_auth.TOKEN_FILE.exists() and google_auth.status() == "signed_out"


def test_mail_is_asked_for_modify_so_that_friday_can_trash_archive_and_mark_mail():
    prefix = "https://www.googleapis.com/auth/"
    assert set(google_auth.SCOPES) == {prefix + "calendar.readonly", prefix + "gmail.modify", prefix + "drive.file",
                                       prefix + "calendar.app.created"}
    assert google_auth.MODIFY_SCOPE == prefix + "gmail.modify"


def test_calendar_is_asked_for_app_created_only():
    assert google_auth.CALENDAR_APP_SCOPE == "https://www.googleapis.com/auth/calendar.app.created"
    assert google_auth.CALENDAR_APP_SCOPE in google_auth.SCOPES


def test_a_missing_scope_saves_nothing(monkeypatch):
    install(monkeypatch, scope="https://www.googleapis.com/auth/calendar.readonly")
    connect_client_only()
    url, results, done = start()
    params = auth_params(url)
    hit(params["redirect_uri"], state=params["state"], code="x")
    assert done.wait(5) and results == [(False, MISSING)]
    assert not google_auth.TOKEN_FILE.exists()


def connect_client_only():
    google_auth.CLIENT_JSON.parent.mkdir(parents=True, exist_ok=True)
    google_auth.CLIENT_JSON.write_text(json.dumps(CLIENT), encoding="utf-8")
    google_auth.load_client()


def test_a_time_out_calls_on_done_once(client_only, monkeypatch):
    monkeypatch.setattr(google_auth, "SIGN_IN_SECONDS", 0.2)
    calls = []
    google_auth.start_sign_in(lambda url: None, lambda ok, message: calls.append((ok, message)))
    time.sleep(0.8)
    assert len(calls) == 1 and calls[0][0] is False
    assert google_auth.status() == "signed_out"


def test_a_second_start_opens_the_same_address_and_starts_nothing_new(client_ready):
    opened = []
    google_auth.start_sign_in(opened.append, lambda ok, message: None)
    google_auth.start_sign_in(opened.append, lambda ok, message: None)
    assert len(opened) == 2 and opened[0] == opened[1]
    assert google_auth.status() == "signing_in"


def test_sign_in_without_a_client_is_not_connected():
    with pytest.raises(google_auth.NotConnected):
        google_auth.start_sign_in(lambda url: None, lambda ok, message: None)


# ---------------------------------------------------------------------------
# Tokens: refresh, caching, invalid grant, the API wrapper
# ---------------------------------------------------------------------------
def test_access_token_is_cached_until_a_minute_before_expiry(client_ready):
    assert google_auth.access_token() == "at-test"
    assert google_auth.access_token() == "at-test"
    assert len(client_ready.posts()) == 1
    post = client_ready.posts()[0]
    form = dict(urllib.parse.parse_qsl(post[3].decode("utf-8")))
    assert post[1] == google_auth.TOKEN_URL
    assert form["grant_type"] == "refresh_token" and form["refresh_token"] == REFRESH_TOKEN
    assert form["client_secret"] == "test-secret-123"


def test_a_token_about_to_expire_is_refreshed_again(monkeypatch):
    fake = install(monkeypatch)
    connect()
    fake.routes.clear()
    fake.route(google_auth.TOKEN_URL, lambda m, u, h, b: json_reply({"access_token": "short", "expires_in": 30}))
    google_auth.access_token()
    google_auth.access_token()
    assert len(fake.posts()) == 2


def test_invalid_grant_marks_the_sign_in_expired(client_ready, monkeypatch):
    client_ready.routes.clear()
    client_ready.route(google_auth.TOKEN_URL, lambda m, u, h, b: json_reply({"error": "invalid_grant"}, 400))
    with pytest.raises(google_auth.NotConnected):
        google_auth.access_token()
    assert google_auth.status() == "expired"


def test_api_retries_once_after_a_401(client_ready):
    seen = []

    def gets(method, url, headers, body):
        seen.append(headers["Authorization"])
        return json_reply({"ok": True}, 401 if len(seen) == 1 else 200)

    client_ready.route("https://www.googleapis.com/", gets)
    assert google_auth.api("https://www.googleapis.com/calendar/v3/x") == {"ok": True}
    assert len(seen) == 2 and len([c for c in client_ready.posts()]) == 2


def test_a_403_gives_the_fixed_message(client_ready):
    client_ready.route("https://www.googleapis.com/", lambda m, u, h, b: json_reply({"error": "SENTINEL-BODY"}, 403))
    with pytest.raises(google_auth.GoogleError) as info:
        google_auth.api("https://www.googleapis.com/calendar/v3/x")
    assert str(info.value) == ("Google refused the request. Check that the Gmail API and the Google Calendar API "
                               "are enabled for your project.")


def test_other_errors_carry_the_status_and_no_body(client_ready):
    client_ready.route("https://www.googleapis.com/", lambda m, u, h, b: (500, b"SENTINEL-BODY"))
    with pytest.raises(google_auth.GoogleError) as info:
        google_auth.api("https://www.googleapis.com/calendar/v3/x")
    assert str(info.value) == "Google returned error 500." and "SENTINEL" not in str(info.value)


def test_a_reply_that_is_not_an_object_is_refused(client_ready):
    client_ready.route("https://www.googleapis.com/", lambda m, u, h, b: (200, b"[1, 2]"))
    with pytest.raises(google_auth.GoogleError):
        google_auth.api("https://www.googleapis.com/calendar/v3/x")


@pytest.mark.parametrize("url", [
    "https://evil.example.com/calendar/v3/x",
    "http://www.googleapis.com/calendar/v3/x",
    "https://www.googleapis.com.evil.example.com/x",
])
def test_other_hosts_are_refused_before_any_call(client_ready, url):
    with pytest.raises(google_auth.GoogleError):
        google_auth.api(url)
    assert client_ready.gets() == []


def test_a_network_failure_says_so_without_the_cause(client_ready, monkeypatch):
    def offline(method, url, headers, body=None, timeout=20):
        raise google_auth.GoogleError("I can't reach Google. Check the internet connection.")

    monkeypatch.setattr(google_auth, "request", offline)
    with pytest.raises(google_auth.GoogleError) as info:
        google_auth.api("https://www.googleapis.com/x")
    assert str(info.value) == "I can't reach Google. Check the internet connection."


def test_request_reports_a_network_failure_without_the_cause():
    with pytest.raises(google_auth.GoogleError) as info:
        REAL_REQUEST("GET", "http://127.0.0.1:9/never", {})   # nothing listens on port 9
    assert str(info.value) == "I can't reach Google. Check the internet connection."
    assert info.value.__cause__ is None and info.value.__suppress_context__ is True


def test_reset_forgets_the_token_and_a_waiting_sign_in(client_ready):
    google_auth.access_token()
    url, results, done = start()
    google_auth.reset()
    assert google_auth.status() != "signing_in"
    assert google_auth._cache["token"] == ""


# ---------------------------------------------------------------------------
# Review fixes: no deadlock, a stuck browser connection, one exchange, never raise
# ---------------------------------------------------------------------------
def test_a_new_client_file_while_reading_the_token_does_not_deadlock(client_ready):
    assert google_auth.status() == "connected"
    google_auth.CLIENT_JSON.write_text(json.dumps({"installed": {"client_id": "other.example.com"}}), encoding="utf-8")
    outcome = []

    def read():
        try:
            google_auth.access_token()
            outcome.append("returned")
        except google_auth.NotConnected:
            outcome.append("not connected")

    worker = threading.Thread(target=read, daemon=True)
    worker.start()
    worker.join(5)
    assert not worker.is_alive(), "access_token() is stuck"
    assert outcome == ["not connected"]


def test_an_idle_browser_connection_does_not_block_the_callback(client_ready):
    url, results, done = start()
    params = auth_params(url)
    port = int(params["redirect_uri"].rsplit(":", 1)[1])
    idle = socket.create_connection(("127.0.0.1", port), timeout=5)   # opens, sends nothing
    try:
        started = time.time()
        assert hit(params["redirect_uri"], state=params["state"], code="x")[0] == 200
        assert time.time() - started < 5
        assert done.wait(5) and results[0][0] is True
    finally:
        idle.close()


def test_only_one_callback_with_the_right_state_is_exchanged(client_ready):
    gate = threading.Event()
    real = client_ready.routes[0][1]

    def slow_token(method, url, headers, body):
        gate.wait(5)
        return real(method, url, headers, body)

    client_ready.routes[0] = (google_auth.TOKEN_URL, slow_token)
    url, results, done = start()
    params = auth_params(url)
    first = {}
    worker = threading.Thread(target=lambda: first.update(answer=hit(params["redirect_uri"], state=params["state"],
                                                                     code="first")), daemon=True)
    worker.start()
    time.sleep(0.3)
    status, body = hit(params["redirect_uri"], state=params["state"], code="second")
    assert status == 200 and "already handled" in body
    gate.set()
    worker.join(5)
    assert done.wait(5) and results == [(True, "Connected to Google.")]
    assert len(client_ready.posts()) == 1


def test_a_save_failure_ends_the_sign_in_with_a_message(client_ready, monkeypatch):
    url, results, done = start()
    params = auth_params(url)

    def disk_full(path, data):
        raise OSError("disk full")

    monkeypatch.setattr(google_auth, "_write_protected", disk_full)
    hit(params["redirect_uri"], state=params["state"], code="x")
    assert done.wait(5)
    assert results == [(False, "Friday couldn't save the sign-in. Press Connect Google to try again.")]


def test_load_client_never_raises_and_keeps_what_is_imported(client_only, monkeypatch):
    assert google_auth.load_client()["client_id"] == "test-client.example.com"
    google_auth.CLIENT_JSON.write_text(json.dumps({"installed": {"client_id": "new.example.com"}}), encoding="utf-8")

    def refuse(data):
        raise google_auth.GoogleError("Friday couldn't protect the Google sign-in on this computer.")

    monkeypatch.setattr(google_auth, "protect", refuse)
    assert google_auth.load_client()["client_id"] == "test-client.example.com"
    assert google_auth.CLIENT_JSON.exists()
    monkeypatch.setattr(google_auth, "_write_protected", lambda path, data: (_ for _ in ()).throw(OSError("full")))
    assert google_auth.load_client()["client_id"] == "test-client.example.com"
    assert google_auth.CLIENT_JSON.exists()


def test_forgetting_the_token_never_raises(client_only):
    google_auth.TOKEN_FILE.mkdir(parents=True)   # a folder where the file should be: unlink fails
    google_auth._forget_token()


# ---------------------------------------------------------------------------
# Writing the Friday calendar: calendar_write, and nothing else
# ---------------------------------------------------------------------------
CAL_ROOT = "https://www.googleapis.com/calendar/v3"
FRIDAY_CAL = "abc123%40group.calendar.google.com"


def test_calendar_write_allows_exactly_the_three_calls(client_ready):
    client_ready.route(CAL_ROOT, lambda m, u, h, b: json_reply({"id": "x@group.calendar.google.com"}))
    google_auth.calendar_write("POST", CAL_ROOT + "/calendars", {"summary": "Friday", "description": "d"})
    google_auth.calendar_write("POST", f"{CAL_ROOT}/calendars/{FRIDAY_CAL}/events", {"summary": "call"})
    google_auth.calendar_write("DELETE", f"{CAL_ROOT}/calendars/{FRIDAY_CAL}/events/abc_123-x")
    assert [(c[0], c[1]) for c in client_ready.calls if c[1].startswith(CAL_ROOT)] == [
        ("POST", CAL_ROOT + "/calendars"),
        ("POST", f"{CAL_ROOT}/calendars/{FRIDAY_CAL}/events"),
        ("DELETE", f"{CAL_ROOT}/calendars/{FRIDAY_CAL}/events/abc_123-x"),
    ]


@pytest.mark.parametrize("method, url, payload", [
    ("POST", CAL_ROOT + "/calendars", {"summary": "Friday", "timeZone": "Asia/Kolkata"}),   # a key not allowed
    ("POST", CAL_ROOT + "/calendars", None),
    ("POST", f"{CAL_ROOT}/calendars/primary/events", {"summary": "x"}),                     # not the Friday kind
    ("POST", f"{CAL_ROOT}/calendars/someone%40example.com/events", {"summary": "x"}),       # an e-mail address
    ("POST", f"{CAL_ROOT}/calendars/{FRIDAY_CAL}/events?sendUpdates=all", {"summary": "x"}),   # a query string
    ("POST", f"{CAL_ROOT}/calendars/{FRIDAY_CAL}/events", None),
    ("DELETE", f"{CAL_ROOT}/calendars/{FRIDAY_CAL}/events/abc", {"x": 1}),                 # a DELETE with a payload
    ("DELETE", f"{CAL_ROOT}/calendars/primary/events/abc", None),
    ("DELETE", f"{CAL_ROOT}/calendars/{FRIDAY_CAL}", None),                                 # the calendar itself
    ("GET", f"{CAL_ROOT}/calendars/{FRIDAY_CAL}/events", None),
    ("PATCH", f"{CAL_ROOT}/calendars/{FRIDAY_CAL}/events/abc", {"summary": "x"}),
    ("POST", "https://www.googleapis.com/calendar/v3/users/me/settings", {"x": 1}),
    ("POST", "https://gmail.googleapis.com/calendar/v3/calendars", {"summary": "x"}),        # another host
])
def test_calendar_write_refuses_anything_else_without_a_call(client_ready, method, url, payload):
    with pytest.raises(google_auth.GoogleError):
        google_auth.calendar_write(method, url, payload)
    assert client_ready.calls == []


def test_calendar_write_refuses_a_sign_in_without_calendar_permission(client_ready):
    google_auth.TOKEN_FILE.unlink()
    connect(scopes=False)
    with pytest.raises(google_auth.NotConnected):
        google_auth.calendar_write("POST", CAL_ROOT + "/calendars", {"summary": "Friday"})
    assert client_ready.calls == [] and google_auth.can_write_calendar() is False


def test_can_write_calendar_follows_the_saved_scopes(client_ready):
    assert google_auth.can_write_calendar() is True    # connect() saves the current SCOPES
    connect()
    assert google_auth.can_write_calendar() is True
    connect(scopes=False)
    assert google_auth.can_write_calendar() is False


def test_calendar_write_gives_a_safe_error_with_the_status(client_ready):
    client_ready.route(CAL_ROOT, lambda m, u, h, b: json_reply({"error": {"message": "secret text"}}, 409))
    with pytest.raises(google_auth.GoogleError) as info:
        google_auth.calendar_write("POST", f"{CAL_ROOT}/calendars/{FRIDAY_CAL}/events", {"id": "x"})
    assert info.value.status == 409 and "secret" not in str(info.value)


def test_calendar_write_accepts_a_204_with_no_body(client_ready):
    client_ready.route(CAL_ROOT, lambda m, u, h, b: (204, b""))
    assert google_auth.calendar_write("DELETE", f"{CAL_ROOT}/calendars/{FRIDAY_CAL}/events/abc") == {}


def test_an_event_insert_can_never_carry_attendees(client_ready):
    payload = {"summary": "call", "start": {"dateTime": "2026-12-28T12:00:00+05:30"},
               "attendees": [{"email": "guest@example.com"}]}
    with pytest.raises(google_auth.GoogleError):
        google_auth.calendar_write("POST", f"{CAL_ROOT}/calendars/{FRIDAY_CAL}/events", payload)
    assert client_ready.calls == []
