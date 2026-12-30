"""
Google sign-in for reading today's calendar and mail (google_auth.py). Standard library only.

- The client (client id and secret, from the file downloaded from Google) and the sign-in (a refresh token) are
  stored encrypted with Windows DPAPI for the current user: data\\google_client.bin and data\\google_token.bin.
- Sign-in: Friday opens Google's page in the browser (PKCE, state checked), and a loopback server on 127.0.0.1
  receives the answer. The passkey or Windows Hello sign-in happens on Google's page; Friday never sees it.
- Only the Google addresses in API_HOSTS are called. Reading uses api(); the only writes are post() (mail: a message's
  modify, trash or untrash) and calendar_write() (the Friday calendar only: create it, add an event, delete an event).
  The calendar scope is calendar.app.created, which lets Friday see and write only the calendars it made itself.
  Sheets: sheet_create, sheet_write (Friday's own quote sheet: tickers and GOOGLEFINANCE formulas only) and sheet_read.
  Drive: drive_find, drive_create, drive_update (a PATCH) and drive_read, for the one portfolio backup file Friday makes
  (drive.file: only files Friday created). No other Drive call exists.
  request() is the one place that uses the network; the tests replace it.
"""

import ctypes
import hashlib
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from base64 import urlsafe_b64encode
from datetime import datetime
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import settings   # the personal or work choice: Google is off on a work computer, or before a choice

HERE = Path(__file__).parent
DATA = HERE / "data"                       # read at call time; tests point the three files at a temporary folder
CLIENT_JSON = DATA / "google_client.json"  # the file the user downloads from Google (removed once imported)
CLIENT_FILE = DATA / "google_client.bin"   # the client, encrypted
TOKEN_FILE = DATA / "google_token.bin"     # the sign-in, encrypted

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
MODIFY_SCOPE = "https://www.googleapis.com/auth/gmail.modify"   # read mail and change its labels (never send or delete)
CALENDAR_APP_SCOPE = "https://www.googleapis.com/auth/calendar.app.created"   # only calendars Friday makes (reminders)
DRIVE_FILE_SCOPE = "https://www.googleapis.com/auth/drive.file"   # the Sheets files Friday makes (its quote sheet)
SCOPES = ("https://www.googleapis.com/auth/calendar.readonly",
          MODIFY_SCOPE,
          DRIVE_FILE_SCOPE,
          CALENDAR_APP_SCOPE)
CALENDAR_ROOT = "https://www.googleapis.com/calendar/v3"
SECONDARY_CALENDAR_SUFFIX = "@group.calendar.google.com"   # a secondary calendar: never primary, never an e-mail address
CALENDAR_CHANGE_TEXT = "Google needs your approval before Friday can copy reminders to your calendar. Press Connect Google."
CALENDAR_REFUSED_TEXT = "Friday only changes its own reminder calendar."
SHEETS_URL = "https://sheets.googleapis.com/v4/spreadsheets"
SHEET_ID = re.compile(r"[A-Za-z0-9_-]+")
SYMBOL = re.compile(r"(NSE|BOM|INDEXNSE|INDEXBOM):[A-Z0-9&_-]{1,20}")
SHEET_ROWS = 499                   # A2:E500 is the most Friday clears or writes
SHEET_TIME_ZONE = "Asia/Kolkata"
SHEET_CHANGE_TEXT = "Google needs your approval before Friday can use its quote sheet. Press Connect Google."
DRIVE_URL = "https://www.googleapis.com/drive/v3/files"
DRIVE_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"
DRIVE_FILE_ID = re.compile(r"[A-Za-z0-9_-]+")
DRIVE_CHANGE_TEXT = "Google needs your approval before Friday can back up your portfolio. Press Connect Google."
DRIVE_OFF_TEXT = ("The Google Drive API is off in your Cloud project. Enable it in Google Cloud Console, "
                  "then try again.")
DRIVE_REFUSED_TEXT = "Google refused the request. Check that the Google Drive API is enabled for your project."
API_HOSTS = ("www.googleapis.com", "gmail.googleapis.com", "sheets.googleapis.com")
SIGN_IN_SECONDS = 300
RETRY_WAITS = (1, 2, 4)            # seconds before each retry of a rate limit or server error (tests set zeros)
RETRY_STATUS = (429, 500, 502, 503)
RATE_LIMIT_WORDS = ("rateLimitExceeded", "RateLimitExceeded")
MESSAGE_CHANGE = re.compile(r"^https://gmail\.googleapis\.com/gmail/v1/users/me/messages/([A-Za-z0-9_-]+)/(modify|trash|untrash)$")
MODIFY_LABELS = ("INBOX", "UNREAD")
USER_LABEL = re.compile(r"Label_[A-Za-z0-9_-]+")   # a tag the user made in Gmail; Friday only adds these, never makes one
CHANGE_TEXT = "Google needs your approval before Friday can change mail. Open Settings and press Connect Google."

MISSING_SCOPE_TEXT = "Google did not grant every permission. Connect again and tick all the boxes."
EXPIRED_TEXT = "Your Google sign-in has expired. Open Settings and connect Google again."
REFUSED_TEXT = ("Google refused the request. Check that the Gmail API and the Google Calendar API are enabled "
                "for your project.")
UNREACHABLE_TEXT = "I can't reach Google. Check the internet connection."

_lock = threading.Lock()          # the waiting sign-in
_token_lock = threading.RLock()   # the cached access token and its refresh (re-entered by load_client -> _forget_token)
_pending = None                   # {"server", "url", "timer"} while a sign-in waits
_cache = {"token": "", "expires": 0.0}


class GoogleError(Exception):
    """Its message is safe to show, speak and log: never a URL, a query, a body, a token or mail text. status is the HTTP
    status when Google answered with one (None otherwise)."""

    def __init__(self, message="", status=None):
        super().__init__(message)
        self.status = status


class NotConnected(GoogleError):
    """Not set up, signed out or expired."""


# ---------------------------------------------------------------------------
# Windows protection (DPAPI, current user)
# ---------------------------------------------------------------------------
class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.c_void_p)]


_dll = {}


def _crypt32():
    if "crypt" not in _dll:
        crypt = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        pointer = ctypes.POINTER(_Blob)
        crypt.CryptProtectData.argtypes = [pointer, ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_void_p,
                                           ctypes.c_void_p, ctypes.c_uint32, pointer]
        crypt.CryptProtectData.restype = ctypes.c_int
        crypt.CryptUnprotectData.argtypes = [pointer, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                             ctypes.c_void_p, ctypes.c_uint32, pointer]
        crypt.CryptUnprotectData.restype = ctypes.c_int
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.LocalFree.restype = ctypes.c_void_p
        _dll.update(crypt=crypt, kernel=kernel)
    return _dll["crypt"], _dll["kernel"]


def _dpapi(data, protect):
    crypt, kernel = _crypt32()
    buffer = ctypes.create_string_buffer(data, len(data) or 1)
    blob_in = _Blob(len(data), ctypes.cast(buffer, ctypes.c_void_p))
    blob_out = _Blob()
    function = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    ok = function(ctypes.byref(blob_in), None, None, None, None, 0x1, ctypes.byref(blob_out))   # 0x1: no prompt
    if not ok:
        raise GoogleError("Friday couldn't protect the Google sign-in on this computer." if protect else
                          "Friday couldn't read the saved Google sign-in on this computer.")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel.LocalFree(blob_out.pbData)


def protect(data: bytes) -> bytes:
    return _dpapi(data, protect=True)


def unprotect(blob: bytes) -> bytes:
    return _dpapi(blob, protect=False)


def _write_protected(path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.parent / (path.name + ".tmp")
    temporary.write_bytes(protect(data))
    os.replace(temporary, path)


def _read_protected(path):
    """The decrypted bytes, or None when there is no file or it cannot be read by this user."""
    if not path.exists():
        return None
    try:
        return unprotect(path.read_bytes())
    except (OSError, GoogleError):
        return None


# ---------------------------------------------------------------------------
# The client
# ---------------------------------------------------------------------------
def _parse_client_json(path):
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    installed = raw.get("installed") if isinstance(raw, dict) else None
    if not isinstance(installed, dict):
        return None
    client_id = installed.get("client_id")
    secret = installed.get("client_secret", "")
    if not isinstance(client_id, str) or not client_id.strip() or not isinstance(secret, str):
        return None
    return {"client_id": client_id.strip(), "client_secret": secret}   # the secret is optional: ""


def _read_client_file():
    data = _read_protected(CLIENT_FILE)
    if data is None:
        return None
    try:
        client = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return client if isinstance(client, dict) and client.get("client_id") else None


def load_client():
    """The imported client, or None. Never raises. A plain client file is encrypted, read back, then removed; a
    new client drops the old sign-in. Any failure leaves the plain file in place and keeps what is imported.
    Off on a work computer, or before a choice: returns None and imports nothing."""
    if not settings.is_personal():
        return None
    if CLIENT_JSON.exists():
        try:
            _import_plain_client()
        except (OSError, GoogleError):
            pass   # the plain file stays; the client already imported keeps working
    try:
        return _read_client_file()
    except (OSError, GoogleError):
        return None


def _import_plain_client():
    client = _parse_client_json(CLIENT_JSON)
    if client is None:
        return   # not a usable client file: left in place and ignored
    previous = _read_protected(CLIENT_FILE)
    _write_protected(CLIENT_FILE, json.dumps(client).encode("utf-8"))
    if _read_client_file() != client:
        if previous is not None:
            _write_protected(CLIENT_FILE, previous)   # put the imported client back
        raise GoogleError("Friday couldn't save the Google client on this computer.")
    CLIENT_JSON.unlink()
    _forget_token()


def _forget_token():
    """Drops the cached access token and the saved sign-in. Never raises."""
    with _token_lock:
        _cache.update(token="", expires=0.0)
    try:
        if TOKEN_FILE.exists():
            TOKEN_FILE.unlink()
    except OSError:
        pass


# ---------------------------------------------------------------------------
# The sign-in state
# ---------------------------------------------------------------------------
def _read_token():
    data = _read_protected(TOKEN_FILE)
    if data is None:
        return None
    try:
        token = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return token if isinstance(token, dict) else None


def status():
    if not settings.is_personal():
        return "off"
    if _pending is not None:
        return "signing_in"
    if load_client() is None:
        return "not_set_up"
    token = _read_token()
    if token is None:
        return "signed_out"
    if token.get("expired"):
        return "expired"
    if token.get("refresh_token"):
        return "connected"
    return "signed_out"


def _json_object(body):
    try:
        data = json.loads(body.decode("utf-8"))
    except (AttributeError, UnicodeDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


# ---------------------------------------------------------------------------
# The one network function (tests replace it)
# ---------------------------------------------------------------------------
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None   # a redirect is not followed: the Authorization header never goes elsewhere


_OPENER = urllib.request.build_opener(_NoRedirect)


def request(method, url, headers, body=None, timeout=20):
    """(status, body bytes). An HTTP error status is returned; a network failure raises GoogleError.
    Raises before any connection is opened on a work computer, or before a choice."""
    if not settings.is_personal():
        raise GoogleError(settings.off_text("Google"))
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with _OPENER.open(req, timeout=timeout) as reply:
            return reply.status, reply.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()
    except (urllib.error.URLError, OSError, ValueError):
        raise GoogleError(UNREACHABLE_TEXT) from None


# ---------------------------------------------------------------------------
# Sign-in on a loopback server
# ---------------------------------------------------------------------------
def _b64(data):
    return urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class _CallbackServer(ThreadingHTTPServer):
    daemon_threads = True   # an idle browser connection never holds up the real callback


class _Handler(BaseHTTPRequestHandler):
    timeout = 10            # a connection that sends nothing is closed after this many seconds

    def log_message(self, format, *args):   # the default prints the request, and so the code
        pass

    def _page(self, status, text):
        body = (f"<!doctype html><meta charset=\"utf-8\"><title>Friday</title><p>{escape(text)}</p>").encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        server = self.server
        if self.headers.get("Host", "") != f"127.0.0.1:{server.server_port}":
            return self._page(403, "Not allowed.")
        parts = urllib.parse.urlsplit(self.path)
        if parts.path != "/":
            return self._page(404, "Not found.")
        query = urllib.parse.parse_qs(parts.query)
        given = (query.get("state") or [""])[0].encode("utf-8")
        if not secrets.compare_digest(given, server.state.encode("utf-8")):
            return self._page(400, "This sign-in link is not valid. Friday is still waiting.")
        with server.lock:                  # only the first callback with the right state is handled
            if server.claimed:
                return self._page(200, "This sign-in was already handled. You can close this tab.")
            server.claimed = True
        if "error" in query:
            self._page(200, "Sign-in did not finish. You can close this tab and return to Friday.")
            return _finish(server, False, "Google sign-in was cancelled or failed. Press Connect Google to try again.")
        code = (query.get("code") or [""])[0]
        ok, message = _exchange(server, code) if code else (False, "Google sign-in failed. Press Connect Google again.")
        self._page(200 if ok else 400, "Friday is connected to Google. You can close this tab." if ok else
                   "Sign-in did not finish. You can close this tab and return to Friday.")
        _finish(server, ok, message)


def _exchange(server, code):
    client = server.client
    form = {"client_id": client["client_id"], "code": code, "code_verifier": server.verifier,
            "redirect_uri": server.redirect_uri, "grant_type": "authorization_code"}
    if client.get("client_secret"):
        form["client_secret"] = client["client_secret"]
    try:
        status_code, body = request("POST", TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"},
                                    urllib.parse.urlencode(form).encode("ascii"))
    except GoogleError as error:
        return False, str(error)
    reply = _json_object(body)
    if status_code != 200 or reply is None:
        return False, "Google did not accept the sign-in. Press Connect Google to try again."
    granted = set(str(reply.get("scope", "")).split())
    if not set(SCOPES) <= granted:
        return False, MISSING_SCOPE_TEXT
    refresh = reply.get("refresh_token")
    if not isinstance(refresh, str) or not refresh:
        return False, "Google did not send a sign-in that lasts. Press Connect Google to try again."
    try:
        _write_protected(TOKEN_FILE, json.dumps({"refresh_token": refresh, "scopes": sorted(granted)}).encode("utf-8"))
    except (OSError, GoogleError):
        return False, "Friday couldn't save the sign-in. Press Connect Google to try again."
    with _token_lock:
        _cache.update(token="", expires=0.0)
    return True, "Connected to Google."


def _close(server):
    threading.Thread(target=lambda: (server.shutdown(), server.server_close()), daemon=True).start()


def _finish(server, ok, message):
    """Ends the waiting sign-in once: the flag goes off first, then on_done is called."""
    global _pending
    with _lock:
        if _pending is None or _pending["server"] is not server:
            return
        pending, _pending = _pending, None
    pending["timer"].cancel()
    _close(server)
    server.on_done(ok, message)


def start_sign_in(open_url, on_done):
    """Opens Google's sign-in page; on_done(ok, message) is called once, when it ends or times out."""
    global _pending
    if not settings.is_personal():
        on_done(False, settings.off_text("Google"))
        return
    client = load_client()
    if client is None:
        raise NotConnected("Save your Google client file as data\\google_client.json, then press Connect Google.")
    with _lock:
        if _pending is not None:
            url = _pending["url"]
            start_new = False
        else:
            start_new = True
            verifier = secrets.token_urlsafe(64)
            state = secrets.token_urlsafe(32)
            challenge = _b64(hashlib.sha256(verifier.encode("ascii")).digest())
            server = _CallbackServer(("127.0.0.1", 0), _Handler)
            server.state, server.verifier, server.client = state, verifier, client
            server.lock, server.claimed = threading.Lock(), False
            server.redirect_uri = f"http://127.0.0.1:{server.server_port}"
            server.on_done = on_done
            params = {"client_id": client["client_id"], "redirect_uri": server.redirect_uri,
                      "response_type": "code", "scope": " ".join(SCOPES), "state": state,
                      "code_challenge": challenge, "code_challenge_method": "S256",
                      "access_type": "offline", "prompt": "consent"}
            url = AUTH_URL + "?" + urllib.parse.urlencode(params)
            timer = threading.Timer(SIGN_IN_SECONDS, lambda: _finish(
                server, False, "The sign-in timed out. Press Connect Google to try again."))
            timer.daemon = True
            _pending = {"server": server, "url": url, "timer": timer}
            threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
            timer.start()
    open_url(url)   # outside the lock: a second press opens the same address and starts nothing new


# ---------------------------------------------------------------------------
# Helpers shared by calendar_read.py and mail.py
# ---------------------------------------------------------------------------
_POLITE_START = re.compile(r"^(?:(?:please|can you|could you)[ ,]+)+")
_POLITE_END = re.compile(r"[ ,]+please$")


def tidy_request(text):
    """The request as plain lower-case words: no name, no final punctuation, no leading or trailing 'please'."""
    import router
    t = router.clean(text or "").lower().strip()
    t = re.sub(r"[?!.]+$", "", t).strip()
    t = _POLITE_END.sub("", _POLITE_START.sub("", t))
    return re.sub(r"\s+", " ", t).strip()


def naive_local(moment):
    """A datetime as local time without a zone (an aware one is converted to this computer's zone)."""
    return moment.astimezone().replace(tzinfo=None) if moment.tzinfo else moment


# ---------------------------------------------------------------------------
# Tokens and the API
# ---------------------------------------------------------------------------
def access_token():
    if not settings.is_personal():
        raise GoogleError(settings.off_text("Google"))
    with _token_lock:
        if _cache["token"] and time.time() < _cache["expires"] - 60:
            return _cache["token"]
        client = load_client()   # first: a new client file drops the old sign-in
        token = _read_token()
        if client is None or token is None or token.get("expired") or not token.get("refresh_token"):
            raise NotConnected(EXPIRED_TEXT if token and token.get("expired") else
                               "Google isn't connected. Open Settings and press Connect Google.")
        form = {"client_id": client["client_id"], "refresh_token": token["refresh_token"],
                "grant_type": "refresh_token"}
        if client.get("client_secret"):
            form["client_secret"] = client["client_secret"]
        status_code, body = request("POST", TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"},
                                    urllib.parse.urlencode(form).encode("ascii"))
        reply = _json_object(body) or {}
        if reply.get("error") == "invalid_grant":
            _write_protected(TOKEN_FILE, json.dumps({"expired": True}).encode("utf-8"))
            _cache.update(token="", expires=0.0)
            raise NotConnected(EXPIRED_TEXT)
        if status_code != 200 or not isinstance(reply.get("access_token"), str):
            raise GoogleError("Google did not refresh the sign-in. Press Connect Google to try again.")
        try:
            lifetime = float(reply.get("expires_in", 3600))
        except (TypeError, ValueError):
            lifetime = 0.0
        _cache.update(token=reply["access_token"], expires=time.time() + lifetime)
        return reply["access_token"]


def api(url, params=None, timeout=None):
    """A GET to a Google API. A 401 refreshes the token once. Returns the JSON object of the reply.
    timeout (seconds) is optional; None keeps the default."""
    if not settings.is_personal():
        raise GoogleError(settings.off_text("Google"))
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in API_HOSTS or parts.username or parts.password:
        raise GoogleError("Friday only calls Google's own addresses.")
    full = url + ("?" + urllib.parse.urlencode(params, doseq=True) if params else "")
    for attempt in (1, 2):
        headers = {"Authorization": f"Bearer {access_token()}", "Accept": "application/json"}
        status_code, body = _send("GET", full, headers, timeout=timeout)
        if status_code == 401 and attempt == 1:
            with _token_lock:
                _cache.update(token="", expires=0.0)
            continue
        break
    if status_code == 403 and not _rate_limited(body):
        raise GoogleError(REFUSED_TEXT)
    if status_code != 200:
        raise GoogleError(f"Google returned error {status_code}.", status=status_code)
    data = _json_object(body)
    if data is None:
        raise GoogleError("Google sent a reply Friday couldn't read.")
    return data


def _rate_limited(body):
    text = body.decode("utf-8", errors="ignore") if isinstance(body, bytes) else ""
    return any(word in text for word in RATE_LIMIT_WORDS)


def _send(method, url, headers, body=None, timeout=None):
    """request(), with the retries: a rate limit or a server error waits RETRY_WAITS and is tried again.
    timeout: seconds for each try (None keeps request's own)."""
    def once():
        if timeout is None:
            return request(method, url, headers, body)
        return request(method, url, headers, body, timeout=timeout)
    status_code, reply = once()
    for wait in RETRY_WAITS:
        retry = status_code in RETRY_STATUS or (status_code == 403 and _rate_limited(reply))
        if not retry:
            break
        time.sleep(wait)
        status_code, reply = once()
    return status_code, reply


# ---------------------------------------------------------------------------
# Changing mail: the one POST, and only to a message's modify, trash or untrash
# ---------------------------------------------------------------------------
def can_change_mail():
    """True when the saved sign-in was granted gmail.modify. A sign-in saved before that is read-only."""
    token = _read_token()
    return bool(token) and MODIFY_SCOPE in (token.get("scopes") or [])


def _modifiable(label):
    return isinstance(label, str) and (label in MODIFY_LABELS or USER_LABEL.fullmatch(label) is not None)


def post(url, payload=None):
    """The only way Friday changes anything. A POST to .../messages/<id>/modify (labels INBOX and UNREAD, or one of
    the user's own Label_ tags, never created or deleted here),
    .../trash or .../untrash. Anything else is refused before any call is made, and so is a sign-in that cannot change."""
    if not settings.is_personal():
        raise GoogleError(settings.off_text("Google"))
    match = MESSAGE_CHANGE.fullmatch(url) if isinstance(url, str) else None
    if match is None:
        raise GoogleError("Friday only changes mail at Google's message addresses.")
    action = match.group(2)
    if action == "modify":
        if not isinstance(payload, dict) or not set(payload) <= {"addLabelIds", "removeLabelIds"}:
            raise GoogleError("Friday only changes mail labels.")
        for values in payload.values():
            if not isinstance(values, list) or not all(_modifiable(v) for v in values):
                raise GoogleError("Friday only changes the INBOX and UNREAD labels and your own tags.")
        body = json.dumps(payload).encode("utf-8")
    elif payload:
        raise GoogleError("Friday sends no details with that change.")
    else:
        body = None
    if not can_change_mail():
        raise NotConnected(CHANGE_TEXT)
    for attempt in (1, 2):
        headers = {"Authorization": f"Bearer {access_token()}", "Content-Type": "application/json",
                   "Accept": "application/json"}
        status_code, reply = _send("POST", url, headers, body)
        if status_code == 401 and attempt == 1:
            with _token_lock:
                _cache.update(token="", expires=0.0)
            continue
        break
    if status_code == 403 and not _rate_limited(reply):
        raise GoogleError(REFUSED_TEXT)
    if status_code not in (200, 204):
        raise GoogleError(f"Google returned error {status_code}.")
    return _json_object(reply) or {}


# ---------------------------------------------------------------------------
# Writing the Friday calendar: calendar_write, the only calendar write
# ---------------------------------------------------------------------------
_EVENT_ID = re.compile(r"[A-Za-z0-9_-]{1,1024}")
EVENT_KEYS = {"id", "summary", "start", "end", "reminders", "extendedProperties", "description"}   # no attendees, ever


def can_write_calendar():
    """True when the saved sign-in was granted calendar.app.created. A sign-in saved before that writes nothing."""
    token = _read_token()
    return bool(token) and CALENDAR_APP_SCOPE in (token.get("scopes") or [])


def _secondary(segment):
    """The calendar id from a URL segment: URL-decoded, and a secondary calendar's id (never primary, never an e-mail)."""
    cal = urllib.parse.unquote(segment)
    if "/" in cal or not cal.endswith(SECONDARY_CALENDAR_SUFFIX) or len(cal) <= len(SECONDARY_CALENDAR_SUFFIX):
        raise GoogleError(CALENDAR_REFUSED_TEXT)
    return cal


def _calendar_target(method, url, payload):
    """(the body bytes or None) for an allowed calendar call; GoogleError for anything else, before any call."""
    if not isinstance(url, str):
        raise GoogleError(CALENDAR_REFUSED_TEXT)
    parts = urllib.parse.urlsplit(url)
    if (parts.scheme != "https" or parts.hostname != "www.googleapis.com" or parts.port is not None
            or parts.username or parts.password or parts.query or parts.fragment):
        raise GoogleError(CALENDAR_REFUSED_TEXT)
    path = parts.path
    root = "/calendar/v3"
    if method == "POST" and path == root + "/calendars":
        if not isinstance(payload, dict) or not set(payload) <= {"summary", "description"}:
            raise GoogleError(CALENDAR_REFUSED_TEXT)
        return json.dumps(payload).encode("utf-8")
    match = re.fullmatch(re.escape(root) + r"/calendars/([^/]+)/events(?:/([^/]+))?", path)
    if match is None:
        raise GoogleError(CALENDAR_REFUSED_TEXT)
    _secondary(match.group(1))
    if method == "POST" and match.group(2) is None:
        if not isinstance(payload, dict) or not set(payload) <= EVENT_KEYS:
            raise GoogleError(CALENDAR_REFUSED_TEXT)
        return json.dumps(payload).encode("utf-8")
    if method == "DELETE" and match.group(2) is not None and payload is None:
        if _EVENT_ID.fullmatch(urllib.parse.unquote(match.group(2))) is None:
            raise GoogleError(CALENDAR_REFUSED_TEXT)
        return None
    raise GoogleError(CALENDAR_REFUSED_TEXT)


def calendar_write(method, url, payload=None):
    """The only calendar write. Allowed, and nothing else: POST .../calendar/v3/calendars (summary and description only),
    POST .../calendars/{cal}/events, and DELETE .../calendars/{cal}/events/{id} (no body). {cal} must be a secondary
    calendar's id. A refused request makes no call. A sign-in that cannot write the calendar makes no call either."""
    body = _calendar_target(method, url, payload)
    if not can_write_calendar():
        raise NotConnected(CALENDAR_CHANGE_TEXT)
    for attempt in (1, 2):
        headers = {"Authorization": f"Bearer {access_token()}", "Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        status_code, reply = _send(method, url, headers, body)
        if status_code == 401 and attempt == 1:
            with _token_lock:
                _cache.update(token="", expires=0.0)
            continue
        break
    if status_code == 403 and not _rate_limited(reply):
        raise GoogleError(REFUSED_TEXT)
    if status_code not in (200, 204):
        raise GoogleError(f"Google returned error {status_code}.", status=status_code)
    return _json_object(reply) or {}


# ---------------------------------------------------------------------------
# Friday's quote sheet: sheet_create, sheet_write, sheet_read (the only Sheets calls)
# ---------------------------------------------------------------------------
def can_use_sheets():
    """True when the saved sign-in was granted drive.file, which Friday's own Sheets files need."""
    token = _read_token()
    return bool(token) and DRIVE_FILE_SCOPE in (token.get("scopes") or [])


def _sheets_ready(sheet_id=None):
    """Refuses before any call: a bad sheet id, work-computer mode, or a sign-in without the sheet permission."""
    if sheet_id is not None and (not isinstance(sheet_id, str) or SHEET_ID.fullmatch(sheet_id) is None):
        raise GoogleError("Friday only uses its own quote sheet.")
    if not settings.is_personal():
        raise GoogleError(settings.off_text("Google"))
    if not can_use_sheets():
        raise NotConnected(SHEET_CHANGE_TEXT)


def _sheet_change(method, url, payload):
    """POST or PUT to a Sheets address, with the one 401 retry that post() has. Returns the JSON reply."""
    body = json.dumps(payload).encode("utf-8")
    for attempt in (1, 2):
        headers = {"Authorization": f"Bearer {access_token()}", "Content-Type": "application/json",
                   "Accept": "application/json"}
        status_code, reply = _send(method, url, headers, body)
        if status_code == 401 and attempt == 1:
            with _token_lock:
                _cache.update(token="", expires=0.0)
            continue
        break
    if status_code == 403 and not _rate_limited(reply):
        raise GoogleError(REFUSED_TEXT)
    if status_code not in (200, 204):
        raise GoogleError(f"Google returned error {status_code}.", status=status_code)
    return _json_object(reply) or {}


def sheet_create(title):
    """A new spreadsheet in India time; returns its id."""
    _sheets_ready()
    reply = _sheet_change("POST", SHEETS_URL,
                          {"properties": {"title": str(title), "timeZone": SHEET_TIME_ZONE,
                                          "autoRecalc": "MINUTE"}})
    sheet_id = reply.get("spreadsheetId")
    if not isinstance(sheet_id, str) or SHEET_ID.fullmatch(sheet_id) is None:
        raise GoogleError("Google sent a sheet Friday couldn't read.")
    return sheet_id


def _formulas(row_number, symbol):
    fields = ("price", "changepct", "name", "tradetime")   # columns B to E
    return [symbol] + [f'=IFERROR(GOOGLEFINANCE(A{row_number},"{field}"),"")' for field in fields]


def sheet_write(sheet_id, rows):
    """Replaces A2:E500 with one row per symbol: the symbol, then GOOGLEFINANCE formulas. A row that is not exactly one
    valid symbol (NSE:, BOM:, INDEXNSE: or INDEXBOM: and A-Z 0-9 & _ -) is refused before any call is made."""
    _sheets_ready(sheet_id)
    if not isinstance(rows, list) or len(rows) > SHEET_ROWS:
        raise GoogleError("Friday writes at most 499 symbols to its quote sheet.")
    values = []
    for number, row in enumerate(rows, start=2):
        if not isinstance(row, list) or len(row) != 1 or not isinstance(row[0], str) \
                or SYMBOL.fullmatch(row[0]) is None:
            raise GoogleError("Friday only writes exchange symbols to its quote sheet.")
        values.append(_formulas(number, row[0]))
    base = f"{SHEETS_URL}/{sheet_id}/values"
    _sheet_change("POST", f"{base}/A2:E500:clear", {})
    if values:
        target = f"A2:E{len(values) + 1}"
        _sheet_change("PUT", f"{base}/{target}?valueInputOption=USER_ENTERED",
                      {"range": target, "majorDimension": "ROWS", "values": values})


def sheet_read(sheet_id, count):
    """The first count rows of A2:E: unformatted values, dates as serial numbers. Empty or error cells are left for
    the caller to read as unavailable."""
    _sheets_ready(sheet_id)
    if not isinstance(count, int) or not 1 <= count <= SHEET_ROWS:
        raise GoogleError("Friday reads at most 499 rows of its quote sheet.")
    data = api(f"{SHEETS_URL}/{sheet_id}/values/A2:E{count + 1}",
               params={"valueRenderOption": "UNFORMATTED_VALUE", "dateTimeRenderOption": "SERIAL_NUMBER"})
    values = data.get("values", [])
    return values if isinstance(values, list) else []


# ---------------------------------------------------------------------------
# The portfolio backup file in Drive: drive_find, drive_create, drive_update, drive_read (the only Drive calls)
# ---------------------------------------------------------------------------
def can_use_drive():
    """True when the saved sign-in was granted drive.file, which Friday's own Drive files need."""
    token = _read_token()
    return bool(token) and DRIVE_FILE_SCOPE in (token.get("scopes") or [])


def _drive_ready(file_id=None):
    """Refuses before any call: a bad file id, work-computer mode, or a sign-in without the file permission."""
    if file_id is not None and (not isinstance(file_id, str) or DRIVE_FILE_ID.fullmatch(file_id) is None):
        raise GoogleError("Friday only backs up to its own Drive file.")
    if not settings.is_personal():
        raise GoogleError(settings.off_text("Google"))
    if not can_use_drive():
        raise NotConnected(DRIVE_CHANGE_TEXT)


def _drive_call(method, url, body=None, content_type=None):
    """GET, POST or PATCH to a Drive address, with the one 401 retry. Returns the reply bytes. A 403 keeps its reason:
    a Drive API that is switched off says so; any other 403 is the fixed refusal."""
    for attempt in (1, 2):
        headers = {"Authorization": f"Bearer {access_token()}", "Accept": "application/json"}
        if content_type:
            headers["Content-Type"] = content_type
        status_code, reply = _send(method, url, headers, body)
        if status_code == 401 and attempt == 1:
            with _token_lock:
                _cache.update(token="", expires=0.0)
            continue
        break
    if status_code == 403 and not _rate_limited(reply):
        raise GoogleError(DRIVE_OFF_TEXT if b"accessNotConfigured" in reply else DRIVE_REFUSED_TEXT)
    if status_code not in (200, 204):
        raise GoogleError(f"Google returned error {status_code}.", status=status_code)
    return reply


def _drive_json(method, url, body=None, content_type=None):
    data = _json_object(_drive_call(method, url, body, content_type))
    if data is None:
        raise GoogleError("Google sent a reply Friday couldn't read.")
    return data


def _multipart(metadata, data):
    """(body bytes, Content-Type) for an upload: the JSON metadata part, then the JSON data part."""
    boundary = "friday" + secrets.token_hex(12)
    body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(metadata)}\r\n"
            f"--{boundary}\r\nContent-Type: application/json\r\n\r\n{json.dumps(data)}\r\n--{boundary}--")
    return body.encode("utf-8"), f"multipart/related; boundary={boundary}"


def _revision_of(file):
    try:
        return int((file.get("appProperties") or {}).get("revision", 0))
    except (TypeError, ValueError):
        return 0


def drive_find(name):
    """The Friday file with this name that is not in the trash: {"id", "revision"} for the highest revision, or None."""
    _drive_ready()
    escaped = str(name).replace("\\", "\\\\").replace("'", "\\'")
    params = {"q": f"name = '{escaped}' and trashed = false", "spaces": "drive",
              "fields": "files(id,appProperties)"}
    files = _drive_json("GET", DRIVE_URL + "?" + urllib.parse.urlencode(params)).get("files")
    if not isinstance(files, list):
        raise GoogleError("Google sent a reply Friday couldn't read.")
    found = [{"id": file["id"], "revision": _revision_of(file)} for file in files
             if isinstance(file, dict) and isinstance(file.get("id"), str) and DRIVE_FILE_ID.fullmatch(file["id"])]
    return max(found, key=lambda entry: entry["revision"]) if found else None


def drive_create(name, data, revision):
    """A new Friday file holding data (JSON), with its revision in appProperties; returns its id."""
    _drive_ready()
    body, content_type = _multipart({"name": str(name), "mimeType": "application/json",
                                     "appProperties": {"revision": str(int(revision))}}, data)
    file_id = _drive_json("POST", DRIVE_UPLOAD_URL + "?uploadType=multipart", body, content_type).get("id")
    if not isinstance(file_id, str) or DRIVE_FILE_ID.fullmatch(file_id) is None:
        raise GoogleError("Google sent a file Friday couldn't read.")
    return file_id


def drive_update(file_id, data, revision):
    """Replaces the content and the revision of one Friday file (a PATCH)."""
    _drive_ready(file_id)
    body, content_type = _multipart({"appProperties": {"revision": str(int(revision))}}, data)
    _drive_call("PATCH", f"{DRIVE_UPLOAD_URL}/{file_id}?uploadType=multipart", body, content_type)


def drive_read(file_id):
    """The JSON object stored in one Friday file."""
    _drive_ready(file_id)
    return _drive_json("GET", f"{DRIVE_URL}/{file_id}?alt=media")


def reset():
    """Forgets the cached token and closes a waiting sign-in (tests use this)."""
    global _pending
    with _lock:
        pending, _pending = _pending, None
    if pending is not None:
        pending["timer"].cancel()
        _close(pending["server"])
    _cache.update(token="", expires=0.0)
