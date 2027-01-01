"""Broker connections for holdings: sign-in (OAuth with PKCE, through the broker's MCP server) and one read of holdings.
Standard library only. Upstox and Zerodha are wired; a new broker is one more BROKERS entry and one row mapping.

- Only the calls on the allow-list are made (McpSession.call): each broker's holdings call by exact tool name and fixed
  arguments (BROKERS; Zerodha's follows pagination with "from"), for Zerodha the quote call (fetch_quotes), and the
  read calls of READS (fetch_read), where only a page number, the IPO status and an IPO id may vary. A Zerodha sign-in
  can place orders, so this list is the guard: nothing that places, changes or cancels is on it.
- Every request goes to the broker's own https host, default port, with no redirects followed. User-Agent "Friday/1.0".
- The client id and the token are kept in memory only. A live token is reused; a 401 signs in once more.
- Errors carry the step, an HTTP status or an exception type: never server text, values or tokens.
"""

import base64
import hashlib
import http.server
import json
import re
import secrets
import socketserver
import time
import urllib.error
import urllib.parse
import urllib.request
import math
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation

USER_AGENT = "Friday/1.0"
REDIRECT_PORT = 8797
REDIRECT_URI = f"http://127.0.0.1:{REDIRECT_PORT}/callback"
CALLBACK_TIMEOUT = 300
PROTOCOL_VERSION = "2025-06-18"
CLIENT_NAME = "Friday"
MAX_PAGES = 20
SYMBOL_RE = re.compile(r"[A-Z0-9&_-]{1,20}")
ERROR_CODE_RE = re.compile(r"^[a-z_]{1,40}$")
EXCHANGE_PREFIX = {"NSE": "NSE", "BSE": "BOM"}
QUOTE_TOOL = "market"         # Zerodha's quote tool: mode "quote" and a list of instruments, nothing else
MAX_QUOTES = 500


@dataclass(frozen=True)
class Broker:
    name: str                  # the account name Friday files holdings under ("Upstox", "Zerodha")
    host: str
    grant_types: tuple
    tool: str                  # the one holdings tool, by exact name
    arguments: dict = field(default_factory=dict)


BROKERS = {
    "upstox": Broker("Upstox", "mcp.upstox.com", ("authorization_code", "refresh_token"), "get-holdings"),
    "zerodha": Broker("Zerodha", "mcp.kite.trade", ("authorization_code",), "portfolio",
                      {"mode": "holdings", "type": "full", "limit": 500}),
}


UPSTOX_PAGE = 30              # the largest page Upstox gives
ZERODHA_PAGE = 500
IPO_STATUSES = ("open", "upcoming")
IPO_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,80}")

# (broker key, topic): the one tool and its fixed arguments.
READS = {
    ("upstox", "funds"): ("get-funds-margin", {}),
    ("upstox", "positions"): ("get-positions", {}),
    ("upstox", "mtf"): ("get-mtf-positions", {}),
    ("upstox", "orders"): ("get-order-book", {}),
    ("upstox", "trades"): ("get-trades", {}),
    ("upstox", "mf_holdings"): ("get-mf-holdings", {}),
    ("upstox", "mf_orders"): ("get-mf-order-book", {"records": UPSTOX_PAGE}),
    ("upstox", "sips"): ("get-mf-sips", {"records": UPSTOX_PAGE}),
    ("upstox", "ipos"): ("get-ipos", {"status": "open", "records": UPSTOX_PAGE}),
    ("upstox", "ipo"): ("get-ipo-details", {}),
    ("upstox", "ipo_applications"): ("get-ipo-orders", {"records": UPSTOX_PAGE}),
    ("upstox", "profile"): ("get-profile", {}),
    ("zerodha", "funds"): ("portfolio", {"mode": "margins"}),
    ("zerodha", "positions"): ("portfolio", {"mode": "positions", "limit": ZERODHA_PAGE}),
    ("zerodha", "orders"): ("orders", {"mode": "list", "limit": ZERODHA_PAGE}),
    ("zerodha", "trades"): ("orders", {"mode": "all_trades", "limit": ZERODHA_PAGE}),
    ("zerodha", "mf_holdings"): ("mutual_funds", {"mode": "holdings"}),
    ("zerodha", "gtt"): ("gtt", {"mode": "list", "limit": ZERODHA_PAGE}),
    ("zerodha", "alerts"): ("alerts", {"mode": "get"}),
    ("zerodha", "profile"): ("portfolio", {"mode": "profile"}),
}


class BrokerError(Exception):
    """Carries only the step name, an HTTP status or an exception type: never server text."""

    def __init__(self, step, status=None, kind=None):
        super().__init__(step)
        self.step = step
        self.status = status
        self.kind = kind


@dataclass(frozen=True)
class Row:
    isin: str
    symbol: str                # "NSE:BEL" or "BOM:500049"; "" when the broker's symbol is not usable
    company: str               # "" when the broker gives no name
    quantity: Decimal          # the broker's quantity, before t1 is added
    t1: Decimal                # unsettled shares
    pledged: Decimal           # collateral (pledged) shares: said, never added
    average: Decimal | None    # None when the broker gives 0 or no average
    mtf: Decimal = Decimal(0)  # margin-funded shares (Zerodha): said, never added
    discrepancy: bool = False  # the broker flags a discrepancy (Zerodha): said


# ---- memory: the client id and the token, never written to disk -----------

_CLIENTS = {}
_TOKENS = {}


def forget(key):
    """Drops the client id and token of one broker key, e.g. "upstox" (after a restart, or when a sign-in is to start
    again). The caches themselves are keyed by the broker's display name."""
    name = BROKERS[key].name
    _CLIENTS.pop(name, None)
    _TOKENS.pop(name, None)


def has_token(key):
    """True when this broker has a live token in memory: a sync then reads at once, with no sign-in page."""
    return BROKERS[key].name in _TOKENS


def metadata_url(broker):
    return f"https://{broker.host}/.well-known/oauth-authorization-server"


# ---- URL checks and transport --------------------------------------------

def check_url(url, host):
    """Allows only https on the broker's host, default port, no userinfo."""
    if not isinstance(url, str):
        raise BrokerError("host check")
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        raise BrokerError("host check") from None
    if (parts.scheme != "https" or parts.hostname != host or port not in (None, 443)
            or parts.username is not None or parts.password is not None):
        raise BrokerError("host check")
    return url


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # a 3xx comes back as an error; it is never followed


_OPENER = urllib.request.build_opener(_NoRedirect)


def urllib_transport(method, url, headers, body):
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with _OPENER.open(req, timeout=30) as resp:
            return resp.status, dict(resp.headers.items()), resp.read()
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers.items()), err.read()


class Client:
    """Every request is host-checked first; 3xx is an error; transport errors show only their type."""

    def __init__(self, transport, host):
        self.transport = transport
        self.host = host

    def request(self, step, method, url, headers=None, body=None):
        check_url(url, self.host)
        try:
            status, rheaders, rbody = self.transport(method, url, {**(headers or {}), "User-Agent": USER_AGENT}, body)
        except Exception as err:
            raise BrokerError(step, kind=type(err).__name__) from None
        if 300 <= status < 400:
            raise BrokerError(step, status=status)
        return status, {k.lower(): v for k, v in rheaders.items()}, rbody


def parse_json(data, step):
    try:
        return json.loads(data)
    except (ValueError, UnicodeDecodeError) as err:
        raise BrokerError(step, kind=type(err).__name__) from None


# ---- sign-in -------------------------------------------------------------

def fetch_metadata(client, broker):
    issuer = f"https://{broker.host}"
    status, _, data = client.request("metadata", "GET", metadata_url(broker), {"Accept": "application/json"})
    if status != 200:
        raise BrokerError("metadata", status=status)
    meta = parse_json(data, "metadata")
    if not isinstance(meta, dict) or meta.get("issuer") != issuer:
        raise BrokerError("metadata")
    for key in ("authorization_endpoint", "token_endpoint", "registration_endpoint"):
        check_url(meta.get(key), broker.host)
    methods = meta.get("code_challenge_methods_supported")
    if not isinstance(methods, list) or "S256" not in methods:
        raise BrokerError("metadata")
    auth_methods = meta.get("token_endpoint_auth_methods_supported")
    if auth_methods is not None and "none" not in auth_methods:
        raise BrokerError("metadata")
    return meta


@dataclass(frozen=True)
class Registration:
    accepted: bool
    status: int
    client_id: str | None = None
    client_secret: str | None = None
    error: str | None = None


def register_client(client, meta, broker):
    payload = {
        "client_name": CLIENT_NAME,
        "redirect_uris": [REDIRECT_URI],
        "token_endpoint_auth_method": "none",
        "grant_types": list(broker.grant_types),
        "response_types": ["code"],
    }
    status, _, data = client.request(
        "register", "POST", meta["registration_endpoint"],
        {"Content-Type": "application/json", "Accept": "application/json"},
        json.dumps(payload).encode())
    try:
        doc = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        doc = {}
    if not isinstance(doc, dict):
        doc = {}
    client_id = doc.get("client_id")
    if status in (200, 201) and isinstance(client_id, str) and client_id:
        secret = doc.get("client_secret")
        return Registration(True, status, client_id=client_id,
                            client_secret=secret if isinstance(secret, str) else None)
    error = doc.get("error")
    if not (isinstance(error, str) and ERROR_CODE_RE.match(error)):
        error = None
    return Registration(False, status, error=error)


def b64url(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def s256_challenge(verifier):
    return b64url(hashlib.sha256(verifier.encode("ascii")).digest())


def make_pkce():
    verifier = secrets.token_urlsafe(64)
    return verifier, s256_challenge(verifier)


def authorize_url(meta, client_id, challenge, state):
    query = urllib.parse.urlencode({
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": REDIRECT_URI,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state,
    })
    return meta["authorization_endpoint"] + "?" + query


def validate_callback(params, expected_state):
    given = params.get("state")
    if not isinstance(given, str) or not secrets.compare_digest(
            given.encode("utf-8"), expected_state.encode("utf-8")):
        raise BrokerError("state check")
    if params.get("error"):
        raise BrokerError("callback")
    code = params.get("code")
    if not isinstance(code, str) or not code:
        raise BrokerError("callback")
    return code


class _CallbackHTTPServer(http.server.HTTPServer):
    def server_bind(self):
        # Skip HTTPServer's reverse-DNS lookup of the bind address; bind to loopback only.
        socketserver.TCPServer.server_bind(self)
        self.server_name = "127.0.0.1"
        self.server_port = self.server_address[1]


class CallbackServer:
    """One-shot local listener on 127.0.0.1. Binds at construction, so it listens before the browser opens."""

    def __init__(self, expected_state, port=REDIRECT_PORT):
        self.expected_state = expected_state
        self.result = {}
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                parts = urllib.parse.urlsplit(self.path)
                if parts.path != "/callback":
                    self._reply(404, "Not found.")
                    return
                params = {k: v[0] for k, v in urllib.parse.parse_qs(parts.query).items()}
                try:
                    outer.result["code"] = validate_callback(params, outer.expected_state)
                    self._reply(200, "Signed in. You can close this tab.")
                except BrokerError as err:
                    outer.result["error"] = err
                    self._reply(400, "Sign-in rejected.")

            def _reply(self, status, text):
                body = text.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, fmt, *args):
                pass

        try:
            self._server = _CallbackHTTPServer(("127.0.0.1", port), Handler)
        except OSError as err:
            raise BrokerError("callback bind", kind=type(err).__name__) from None
        self.server_address = self._server.server_address
        self.port = self._server.server_address[1]

    def wait(self, timeout=CALLBACK_TIMEOUT):
        self._server.timeout = 0.5
        deadline = time.monotonic() + timeout
        while not self.result and time.monotonic() < deadline:
            self._server.handle_request()
        if "error" in self.result:
            raise self.result["error"]
        if "code" not in self.result:
            raise BrokerError("callback timeout")
        return self.result["code"]

    def close(self):
        self._server.server_close()


def exchange_code(client, meta, reg, code, verifier):
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT_URI,
        "client_id": reg.client_id,
        "code_verifier": verifier,
    }
    if reg.client_secret:
        form["client_secret"] = reg.client_secret
    status, _, data = client.request(
        "token", "POST", meta["token_endpoint"],
        {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        urllib.parse.urlencode(form).encode())
    if status != 200:
        raise BrokerError("token", status=status)
    doc = parse_json(data, "token")
    if not isinstance(doc, dict) or not isinstance(doc.get("access_token"), str):
        raise BrokerError("token")
    return doc["access_token"]


def _sign_in(broker, open_browser, timeout, transport, make_callback):
    """The whole sign-in: metadata, registration (once, then kept in memory), the browser, the code, the token."""
    client = Client(transport, broker.host)
    meta = fetch_metadata(client, broker)
    reg = _CLIENTS.get(broker.name)
    if reg is None:
        reg = register_client(client, meta, broker)
        if not reg.accepted:
            raise BrokerError("registration", status=reg.status)
        _CLIENTS[broker.name] = reg
    verifier, challenge = make_pkce()
    state = secrets.token_urlsafe(32)
    callback = make_callback(state)
    try:
        open_browser(authorize_url(meta, reg.client_id, challenge, state))
        code = callback.wait(timeout)
    finally:
        callback.close()
    token = exchange_code(client, meta, reg, code, verifier)
    _TOKENS[broker.name] = token
    return token


# ---- the holdings read ---------------------------------------------------

def parse_sse(text):
    """Parse a text/event-stream body into its JSON messages (multi-line data joined with newlines)."""
    messages, data_lines = [], []

    def flush():
        if data_lines:
            payload = "\n".join(data_lines)
            data_lines.clear()
            try:
                messages.append(json.loads(payload))
            except ValueError:
                raise BrokerError("sse parse") from None

    for line in text.splitlines():
        if line == "":
            flush()
        elif line.startswith(":"):
            continue
        elif line.startswith("data:"):
            value = line[5:]
            data_lines.append(value[1:] if value.startswith(" ") else value)
    flush()
    return messages


def parse_reply(content_type, data, step):
    ctype = content_type.split(";")[0].strip().lower()
    if ctype == "application/json":
        doc = parse_json(data, step)
        return doc if isinstance(doc, list) else [doc]
    if ctype == "text/event-stream":
        try:
            return parse_sse(data.decode("utf-8"))
        except UnicodeDecodeError as err:
            raise BrokerError(step, kind=type(err).__name__) from None
    raise BrokerError(step)


def find_rows(doc, depth=0):
    if depth > 3:
        return None
    if isinstance(doc, list) and all(isinstance(x, dict) for x in doc):
        return doc
    if isinstance(doc, dict):
        for key in ("holdings", "data", "items", "result"):
            if key in doc:
                rows = find_rows(doc[key], depth + 1)
                if rows is not None:
                    return rows
        for value in doc.values():
            rows = find_rows(value, depth + 1)
            if rows is not None:
                return rows
    return None


def extract_page(result):
    """(rows, has_more) from a tools/call result. Refuses an error result or a body with no rows."""
    if not isinstance(result, dict) or result.get("isError"):
        raise BrokerError("tools/call")
    candidates = []
    if "structuredContent" in result:
        candidates.append(result["structuredContent"])
    for item in result.get("content") or []:
        if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str):
            try:
                candidates.append(json.loads(item["text"]))
            except ValueError:
                continue
    for candidate in candidates:
        rows = find_rows(candidate)
        if rows is not None:
            pagination = candidate.get("pagination") if isinstance(candidate, dict) else None
            more = isinstance(pagination, dict) and pagination.get("has_more") is True
            return rows, more
    raise BrokerError("holdings parse")


class McpSession:
    def __init__(self, client, token, broker):
        self.client = client
        self.token = token
        self.broker = broker
        self.session_id = None
        self.protocol = None
        self._next_id = 1

    def _headers(self):
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.protocol:
            headers["MCP-Protocol-Version"] = self.protocol
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        return headers

    def _post(self, step, payload):
        body = json.dumps(payload).encode("utf-8")
        url = f"https://{self.broker.host}/mcp"
        status, rheaders, data = self.client.request(step, "POST", url, self._headers(), body)
        if rheaders.get("mcp-session-id"):
            self.session_id = rheaders["mcp-session-id"]
        if status not in (200, 202):
            raise BrokerError(step, status=status)
        return status, rheaders, data

    def _rpc(self, step, method, params):
        rid = self._next_id
        self._next_id += 1
        status, rheaders, data = self._post(step, {"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        if status == 202:
            raise BrokerError(step)
        for message in parse_reply(rheaders.get("content-type", ""), data, step):
            if isinstance(message, dict) and message.get("id") == rid:
                if "error" in message or "result" not in message:
                    raise BrokerError(step)
                return message["result"]
        raise BrokerError(step)

    def initialize(self):
        result = self._rpc("initialize", "initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": CLIENT_NAME, "version": "1.0"},
        })
        version = result.get("protocolVersion") if isinstance(result, dict) else None
        self.protocol = version if isinstance(version, str) else PROTOCOL_VERSION

    def notify(self, method):
        self._post("initialized", {"jsonrpc": "2.0", "method": method})

    def list_tools(self):
        result = self._rpc("tools/list", "tools/list", {})
        tools = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(tools, list):
            raise BrokerError("tools/list")
        return [t["name"] for t in tools if isinstance(t, dict) and isinstance(t.get("name"), str)]

    def call(self, name, arguments):
        """Calls one tool, and only the calls on the allow-list: the broker's holdings call (its fixed arguments, plus
        "from" for paging), and for Zerodha the quote call ("market", mode "quote", a list of instruments)."""
        if not _allowed(self.broker, name, arguments):
            raise BrokerError("tool allow-list")
        return self._rpc("tools/call", "tools/call", {"name": name, "arguments": dict(arguments)})


def _whole(value, least):
    return isinstance(value, int) and not isinstance(value, bool) and value >= least


def _allowed(broker, name, arguments):
    if not isinstance(arguments, dict):
        return False
    if name == broker.tool:
        rest = {k: v for k, v in arguments.items() if k != "from"}
        if rest == dict(broker.arguments) and ("from" not in arguments or _whole(arguments["from"], 0)):
            return True
    if broker.name == "Zerodha" and name == QUOTE_TOOL:
        instruments = arguments.get("instruments")
        return (set(arguments) == {"mode", "instruments"} and arguments.get("mode") == "quote"
                and isinstance(instruments, list) and all(isinstance(s, str) for s in instruments))
    key = broker.name.lower()
    return any(owner == key and name == tool and _read_arguments(topic, fixed, arguments)
               for (owner, topic), (tool, fixed) in READS.items())


def _read_arguments(topic, fixed, arguments):
    """True when arguments are the fixed ones, changed only in what that read may vary."""
    rest = dict(arguments)
    if "from" in rest and (fixed.get("limit") != ZERODHA_PAGE or not _whole(rest.pop("from"), 0)):
        return False
    if "page_number" in rest and (fixed.get("records") != UPSTOX_PAGE or not _whole(rest.pop("page_number"), 1)):
        return False
    if topic == "ipo":
        ipo_id = rest.pop("ipoId", None)
        if not (isinstance(ipo_id, str) and IPO_ID_RE.fullmatch(ipo_id)):
            return False
    if topic == "ipos":
        if rest.pop("status", None) not in IPO_STATUSES:
            return False
        fixed = {k: v for k, v in fixed.items() if k != "status"}
    return rest == fixed


def _number(value, step="row parse"):
    if value is None or (isinstance(value, str) and not value.strip()):
        return Decimal(0)
    if isinstance(value, bool):
        raise BrokerError(step)
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        raise BrokerError(step) from None
    if not number.is_finite():
        raise BrokerError(step)
    return number


def map_row(name, raw):
    """One broker row as a Row. The broker's field names differ; a symbol that is not NSE or BSE with A-Z 0-9 & _ -
    gives symbol "" so the caller lists it as skipped. The name is kept as the broker gives it, maybe empty."""
    if not isinstance(raw, dict):
        raise BrokerError("row parse")
    if name == "upstox":
        raw_symbol, company = raw.get("trading_symbol"), raw.get("company_name")
    elif name == "zerodha":
        raw_symbol, company = raw.get("tradingsymbol"), ""
    else:
        raise BrokerError("unknown broker")
    exchange = str(raw.get("exchange") or "").upper()
    prefix = EXCHANGE_PREFIX.get(exchange)
    text = str(raw_symbol or "").strip().upper()
    symbol = f"{prefix}:{text}" if prefix and SYMBOL_RE.fullmatch(text) else ""
    average_value = _number(raw.get("average_price"))
    mtf = raw.get("mtf")
    mtf_quantity = _number(mtf.get("quantity")) if isinstance(mtf, dict) else Decimal(0)
    return Row(
        isin=str(raw.get("isin") or ""),
        symbol=symbol,
        company=str(company or "").strip(),
        quantity=_number(raw.get("quantity")),
        t1=_number(raw.get("t1_quantity")),
        pledged=_number(raw.get("collateral_quantity")),
        average=average_value if average_value > 0 else None,
        mtf=mtf_quantity,
        discrepancy=raw.get("discrepancy") is True,
    )


def _read(broker, token, transport):
    client = Client(transport, broker.host)
    session = McpSession(client, token, broker)
    session.initialize()
    session.notify("notifications/initialized")
    if broker.tool not in session.list_tools():
        raise BrokerError("holdings tool missing")
    raws = []
    arguments = dict(broker.arguments)
    for _ in range(MAX_PAGES):
        page, more = extract_page(session.call(broker.tool, arguments))
        raws.extend(page)
        if not more:
            return [map_row(broker.name.lower(), raw) for raw in raws]
        arguments = {**broker.arguments, "from": len(raws)}
    raise BrokerError("pagination")


def sign_in(broker, open_browser, timeout=CALLBACK_TIMEOUT, transport=urllib_transport, make_callback=None):
    """Signs in to one broker and keeps the token in memory. Reads nothing: no holdings, no quote, no tool call.
    open_browser gets the sign-in URL. Raises BrokerError; the error names a step, never a token."""
    if broker not in BROKERS:
        raise BrokerError("unknown broker")
    _sign_in(BROKERS[broker], open_browser, timeout, transport, make_callback or CallbackServer)


def fetch_holdings(broker, open_browser, timeout=CALLBACK_TIMEOUT, transport=urllib_transport, make_callback=None):
    """The holdings of one broker, as Rows. Signs in when there is no live token; a 401 signs in once more.
    open_browser gets the sign-in URL. Raises BrokerError."""
    if broker not in BROKERS:
        raise BrokerError("unknown broker")
    cfg = BROKERS[broker]
    make_callback = make_callback or CallbackServer
    token = _TOKENS.get(cfg.name)
    if token is None:
        token = _sign_in(cfg, open_browser, timeout, transport, make_callback)
    try:
        return _read(cfg, token, transport)
    except BrokerError as err:
        if err.status != 401:
            raise
    _TOKENS.pop(cfg.name, None)
    token = _sign_in(cfg, open_browser, timeout, transport, make_callback)
    return _read(cfg, token, transport)


# ---- the other reads (fetch_read) ------------------------------------------

@dataclass(frozen=True)
class Read:
    pages: list                # the data of each page, as the broker sent it
    complete: bool             # False when more pages remained after MAX_PAGES


def _document(result):
    """The data of a tools/call reply: structuredContent, else the first text that is JSON."""
    if not isinstance(result, dict) or result.get("isError"):
        raise BrokerError("tools/call")
    if "structuredContent" in result:
        return result["structuredContent"]
    for item in result.get("content") or []:
        if isinstance(item, dict) and isinstance(item.get("text"), str):
            try:
                return json.loads(item["text"])
            except ValueError:
                continue
    raise BrokerError("read parse")


def _open_session(cfg, token, transport, tool):
    session = McpSession(Client(transport, cfg.host), token, cfg)
    session.initialize()
    session.notify("notifications/initialized")
    if tool not in session.list_tools():
        raise BrokerError("read tool missing")
    return session


def _pages(session, tool, fixed):
    pages, arguments = [], dict(fixed)
    for number in range(1, MAX_PAGES + 1):
        page = _document(session.call(tool, arguments))
        pages.append(page)
        pagination = page.get("pagination") if isinstance(page, dict) else None
        if "limit" in fixed and isinstance(pagination, dict) and pagination.get("has_more") is True:
            arguments = {**fixed, "from": number * fixed["limit"]}
        elif "records" in fixed and len(find_rows(page) or []) >= fixed["records"]:
            arguments = {**fixed, "page_number": number + 1}
        else:
            return Read(pages, True)
    return Read(pages, False)


def _ipo_id(session, name):
    """The id of the one open or upcoming IPO whose name contains `name`."""
    wanted = " ".join(str(name or "").casefold().split())
    if not wanted:
        raise BrokerError("ipo name")
    tool, fixed = READS[("upstox", "ipos")]
    found = set()
    for status in IPO_STATUSES:
        for page in _pages(session, tool, {**fixed, "status": status}).pages:
            for row in find_rows(page) or []:
                title = str(row.get("name") or row.get("company_name") or "")
                if wanted in " ".join(title.casefold().split()) and isinstance(row.get("id"), str):
                    found.add(row["id"])
    if len(found) != 1:
        raise BrokerError("ipo name")
    return found.pop()


def _read_topic(cfg, token, transport, topic, status, name):
    tool, fixed = READS[(cfg.name.lower(), topic)]
    session = _open_session(cfg, token, transport, tool)
    if topic == "ipos":
        fixed = {**fixed, "status": status}
    if topic == "ipo":
        fixed = {"ipoId": _ipo_id(session, name)}
    return _pages(session, tool, fixed)


def fetch_read(broker, topic, open_browser, *, status="open", name="", timeout=CALLBACK_TIMEOUT,
               transport=urllib_transport, make_callback=None):
    """One read of READS, as a Read. Signs in when there is no live token; a 401 signs in once more.
    open_browser gets the sign-in URL. Raises BrokerError."""
    if (broker, topic) not in READS:
        raise BrokerError("unknown read")
    cfg = BROKERS[broker]
    make_callback = make_callback or CallbackServer
    token = _TOKENS.get(cfg.name)
    if token is None:
        token = _sign_in(cfg, open_browser, timeout, transport, make_callback)
    try:
        return _read_topic(cfg, token, transport, topic, status, name)
    except BrokerError as err:
        if err.status != 401:
            raise
    _TOKENS.pop(cfg.name, None)
    token = _sign_in(cfg, open_browser, timeout, transport, make_callback)
    return _read_topic(cfg, token, transport, topic, status, name)


# ---- quotes (Zerodha only, with a token already in memory) ------------------

def fetch_quotes(key, symbols, transport=urllib_transport):
    """Last prices from Zerodha for the NSE symbols given: {symbol: (price, change_pct, traded)}. Never signs in: with no
    token in memory it returns {} and makes no request. A 401 drops the token and raises BrokerError. Symbols that are
    not NSE:<symbol> (BSE codes, indices) are not sent; a quote with no usable price or trade time is left out."""
    if key != "zerodha":
        return {}
    cfg = BROKERS[key]
    token = _TOKENS.get(cfg.name)
    wanted = [s for s in dict.fromkeys(symbols)
              if isinstance(s, str) and s.startswith("NSE:") and SYMBOL_RE.fullmatch(s[4:])]
    if token is None or not wanted:
        return {}
    found = {}
    for start in range(0, len(wanted), MAX_QUOTES):
        found.update(_read_quotes(cfg, token, wanted[start:start + MAX_QUOTES], transport))
    return found


def _read_quotes(cfg, token, symbols, transport):
    session = McpSession(Client(transport, cfg.host), token, cfg)
    try:
        session.initialize()
        session.notify("notifications/initialized")
        result = session.call(QUOTE_TOOL, {"mode": "quote", "instruments": list(symbols)})
    except BrokerError as err:
        if err.status == 401:
            _TOKENS.pop(cfg.name, None)
        raise
    return _quote_rows(result, symbols)


def _finite(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _trade_time(value):
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def _quote_document(result):
    if not isinstance(result, dict):
        raise BrokerError("quote parse")
    doc = result.get("structuredContent")
    if not isinstance(doc, dict) or "data" not in doc:
        content = result.get("content")
        try:
            doc = json.loads(content[0]["text"])
        except (TypeError, KeyError, IndexError, ValueError):
            raise BrokerError("quote parse") from None
    data = doc.get("data") if isinstance(doc, dict) else None
    if not isinstance(data, dict):
        raise BrokerError("quote parse")
    return data


def _quote_rows(result, symbols):
    data = _quote_document(result)
    found = {}
    for symbol in symbols:
        raw = data.get(symbol)
        if not isinstance(raw, dict):
            continue
        price = _finite(raw.get("last_price"))
        traded = _trade_time(raw.get("last_trade_time"))
        if price is None or price <= 0 or traded is None:
            continue
        ohlc = raw.get("ohlc")
        close = _finite(ohlc.get("close")) if isinstance(ohlc, dict) else None
        change = (price - close) / close * 100 if close is not None and close > 0 else None
        if change is not None and not math.isfinite(change):
            change = None
        found[symbol] = (price, change, traded)
    return found
