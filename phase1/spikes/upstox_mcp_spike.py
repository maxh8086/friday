"""Read-only spike: can an app of our own connect to Upstox's MCP server and read holdings?

Standard library only. Nothing is written to disk: the client id and tokens live in memory.

    python upstox_mcp_spike.py --register-only   steps 1-2 only (metadata + dynamic registration), no browser
    python upstox_mcp_spike.py                   full flow: sign in in the browser, initialize, list tools, read holdings
    python upstox_mcp_spike.py --show            also print the holdings values (do NOT paste that part anywhere)

Default output holds tool names, the holdings count and the holdings field names only: no values,
no account ids, no tokens, no raw server bodies, and only the step name, exception type or HTTP status
when something fails.

Every request goes to https://mcp.upstox.com. Redirects are refused, so a token is never sent elsewhere.
"""

import argparse
import base64
import hashlib
import http.server
import json
import re
import secrets
import socketserver
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

HOST = "mcp.upstox.com"
ISSUER = f"https://{HOST}"
METADATA_URL = ISSUER + "/.well-known/oauth-authorization-server"
TOKEN_URL = ISSUER + "/token"
MCP_URL = ISSUER + "/mcp"
REDIRECT_PORT = 8797
REDIRECT_URI = f"http://127.0.0.1:{REDIRECT_PORT}/callback"
CALLBACK_TIMEOUT = 300
PROTOCOL_VERSION = "2025-06-18"
CLIENT_NAME = "Friday"
USER_AGENT = "Friday/1.0"
GRANT_TYPES = ["authorization_code", "refresh_token"]
BROKERS = {"upstox": ("mcp.upstox.com", ["authorization_code", "refresh_token"]),
           "zerodha": ("mcp.kite.trade", ["authorization_code"])}
# The one call each broker may receive: the tool by exact name, with fixed arguments. Zerodha groups reads under
# "portfolio"; the mode picks holdings. Nothing else is ever called.
CALLS = {"upstox": ("get-holdings", {}),
         "zerodha": ("portfolio", {"mode": "holdings", "type": "full", "limit": 500})}
HOLDINGS_CALL = CALLS["upstox"]
FORBIDDEN_WORDS = ("place", "order", "modify", "cancel", "exit", "convert", "create", "delete", "update")
ERROR_CODE_RE = re.compile(r"^[a-z_]{1,40}$")


def set_broker(name):
    """Points every request at one broker's server. Only that host is allowed afterwards."""
    global HOST, ISSUER, METADATA_URL, TOKEN_URL, MCP_URL, GRANT_TYPES, HOLDINGS_CALL
    HOST, GRANT_TYPES = BROKERS[name]
    HOLDINGS_CALL = CALLS[name]
    ISSUER = f"https://{HOST}"
    METADATA_URL = ISSUER + "/.well-known/oauth-authorization-server"
    TOKEN_URL = ISSUER + "/token"
    MCP_URL = ISSUER + "/mcp"


def pick_holdings_tool(names):
    return HOLDINGS_CALL[0] if HOLDINGS_CALL[0] in names else None


class SpikeError(Exception):
    """Carries only the step name, an HTTP status or an exception type: never server text."""

    def __init__(self, step, status=None, kind=None):
        super().__init__(step)
        self.step = step
        self.status = status
        self.kind = kind


def check_url(url):
    """Allow only https on mcp.upstox.com, default port, no userinfo."""
    if not isinstance(url, str):
        raise SpikeError("host check")
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        raise SpikeError("host check") from None
    if (parts.scheme != "https" or parts.hostname != HOST or port not in (None, 443)
            or parts.username is not None or parts.password is not None):
        raise SpikeError("host check")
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

    def __init__(self, transport):
        self.transport = transport

    def request(self, step, method, url, headers=None, body=None):
        check_url(url)
        try:
            status, rheaders, rbody = self.transport(method, url, {**(headers or {}), "User-Agent": USER_AGENT}, body)
        except Exception as err:
            raise SpikeError(step, kind=type(err).__name__) from None
        if 300 <= status < 400:
            raise SpikeError(step, status=status)
        return status, {k.lower(): v for k, v in rheaders.items()}, rbody


def parse_json(data, step):
    try:
        return json.loads(data)
    except (ValueError, UnicodeDecodeError) as err:
        raise SpikeError(step, kind=type(err).__name__) from None


def fetch_metadata(client):
    status, _, data = client.request("metadata", "GET", METADATA_URL, {"Accept": "application/json"})
    if status != 200:
        raise SpikeError("metadata", status=status)
    meta = parse_json(data, "metadata")
    if not isinstance(meta, dict) or meta.get("issuer") != ISSUER:
        raise SpikeError("metadata")
    for key in ("authorization_endpoint", "token_endpoint", "registration_endpoint"):
        check_url(meta.get(key))
    methods = meta.get("code_challenge_methods_supported")
    if not isinstance(methods, list) or "S256" not in methods:
        raise SpikeError("metadata")
    auth_methods = meta.get("token_endpoint_auth_methods_supported")
    if auth_methods is not None and "none" not in auth_methods:
        raise SpikeError("metadata")
    return meta


class Registration:
    def __init__(self, accepted, status, client_id=None, client_secret=None, error=None):
        self.accepted = accepted
        self.status = status
        self.client_id = client_id
        self.client_secret = client_secret
        self.error = error


def register_client(client, meta):
    payload = {
        "client_name": CLIENT_NAME,
        "redirect_uris": [REDIRECT_URI],
        "token_endpoint_auth_method": "none",
        "grant_types": list(GRANT_TYPES),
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


def registration_line(reg):
    if reg.accepted:
        return "registration accepted"
    line = f"registration refused (HTTP {reg.status})"
    if reg.error:
        line += f": {reg.error}"
    return line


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
        raise SpikeError("state check")
    if params.get("error"):
        raise SpikeError("callback")
    code = params.get("code")
    if not isinstance(code, str) or not code:
        raise SpikeError("callback")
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
                except SpikeError as err:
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
            raise SpikeError("callback bind", kind=type(err).__name__) from None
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
            raise SpikeError("callback timeout")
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
        raise SpikeError("token", status=status)
    doc = parse_json(data, "token")
    if not isinstance(doc, dict) or not isinstance(doc.get("access_token"), str):
        raise SpikeError("token")
    return doc["access_token"]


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
                raise SpikeError("sse parse") from None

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
            raise SpikeError(step, kind=type(err).__name__) from None
    raise SpikeError(step)


def is_holdings_tool(name):
    if not isinstance(name, str):
        return False
    low = name.lower()
    return "holding" in low and not any(word in low for word in FORBIDDEN_WORDS)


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


def extract_holdings(result):
    if not isinstance(result, dict) or result.get("isError"):
        raise SpikeError("tools/call")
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
            return rows
    raise SpikeError("holdings parse")


class McpSession:
    def __init__(self, client, token):
        self.client = client
        self.token = token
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
        status, rheaders, data = self.client.request(step, "POST", MCP_URL, self._headers(), body)
        if rheaders.get("mcp-session-id"):
            self.session_id = rheaders["mcp-session-id"]
        if status not in (200, 202):
            raise SpikeError(step, status=status)
        return status, rheaders, data

    def _rpc(self, step, method, params):
        rid = self._next_id
        self._next_id += 1
        status, rheaders, data = self._post(step, {"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        if status == 202:
            raise SpikeError(step)
        for message in parse_reply(rheaders.get("content-type", ""), data, step):
            if isinstance(message, dict) and message.get("id") == rid:
                if "error" in message or "result" not in message:
                    raise SpikeError(step)
                return message["result"]
        raise SpikeError(step)

    def initialize(self):
        result = self._rpc("initialize", "initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": CLIENT_NAME, "version": "spike"},
        })
        version = result.get("protocolVersion") if isinstance(result, dict) else None
        self.protocol = version if isinstance(version, str) else PROTOCOL_VERSION

    def notify(self, step, method):
        self._post(step, {"jsonrpc": "2.0", "method": method})

    def list_tools(self):
        result = self._rpc("tools/list", "tools/list", {})
        tools = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(tools, list):
            raise SpikeError("tools/list")
        return [t for t in tools if isinstance(t, dict) and isinstance(t.get("name"), str)]

    def call_holdings(self, name):
        tool, arguments = HOLDINGS_CALL
        if name != tool:
            raise SpikeError("tool allow-list")
        result = self._rpc("tools/call", "tools/call", {"name": tool, "arguments": dict(arguments)})
        return extract_holdings(result)


def format_report(rows, show=False):
    fields = sorted({key for row in rows for key in row})
    lines = [f"holdings: {len(rows)}", "fields: " + (", ".join(fields) if fields else "(none)")]
    if show:
        lines.append("--show: holdings values follow. Do NOT paste this part into any chat or assistant.")
        lines.extend(json.dumps(row, default=str) for row in rows)
    return lines


def run(args, transport=urllib_transport, open_browser=webbrowser.open, make_callback=None, out=print):
    make_callback = make_callback or CallbackServer
    try:
        set_broker(getattr(args, "broker", "upstox"))
        client = Client(transport)
        meta = fetch_metadata(client)
        reg = register_client(client, meta)
        if args.register_only or not reg.accepted:
            out(registration_line(reg))
            return 0 if reg.accepted else 1

        verifier, challenge = make_pkce()
        state = secrets.token_urlsafe(32)
        callback = make_callback(state)
        try:
            url = authorize_url(meta, reg.client_id, challenge, state)
            out("Opening the browser to sign in. If it does not open, use this URL:")
            out(url)
            open_browser(url)
            code = callback.wait(CALLBACK_TIMEOUT)
        finally:
            callback.close()

        token = exchange_code(client, meta, reg, code, verifier)
        session = McpSession(client, token)
        session.initialize()
        session.notify("initialized", "notifications/initialized")
        names = [t["name"] for t in session.list_tools()]
        out("tools: " + (", ".join(names) if names else "(none)"))
        tool = pick_holdings_tool(names)
        if tool is None:
            out("no holdings tool in the list above; stopping without a call")
            return 1
        out(f"calling {tool} with no arguments")
        rows = session.call_holdings(tool)
        for line in format_report(rows, show=args.show):
            out(line)
        return 0
    except SpikeError as err:
        detail = f" (HTTP {err.status})" if err.status else ""
        detail += f" ({err.kind})" if err.kind else ""
        out(f"failed at step {err.step}{detail}")
        return 1
    except Exception as err:  # only the type, never the message
        out(f"failed with unexpected {type(err).__name__}")
        return 1


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Read-only Upstox MCP holdings spike.")
    parser.add_argument("--show", action="store_true",
                        help="also print holdings values (do not paste that part anywhere)")
    parser.add_argument("--broker", choices=sorted(BROKERS), default="upstox")
    parser.add_argument("--register-only", action="store_true",
                        help="only fetch metadata and register the client; no browser")
    return parser.parse_args(argv)


def main(argv=None):
    return run(parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
