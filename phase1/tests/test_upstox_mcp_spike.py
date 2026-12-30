"""Tests for the read-only Upstox MCP holdings spike. No network: every HTTP call goes to a fake server."""

import base64
import hashlib
import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "spikes"))
import upstox_mcp_spike as spike  # noqa: E402

META = {
    "issuer": "https://mcp.upstox.com",
    "authorization_endpoint": "https://mcp.upstox.com/authorize",
    "token_endpoint": "https://mcp.upstox.com/token",
    "registration_endpoint": "https://mcp.upstox.com/register",
    "code_challenge_methods_supported": ["S256"],
    "token_endpoint_auth_methods_supported": ["none"],
}


def as_json(obj, status=200, ctype="application/json"):
    return status, {"content-type": ctype}, json.dumps(obj).encode()


class FakeServer:
    """Stands in for mcp.upstox.com and records every call it receives."""

    def __init__(self, meta=META, reg=None, tools=None, call_result=None,
                 mcp_ctype="application/json", session_id=None):
        self.meta = meta
        self.reg = reg if reg is not None else as_json(
            {"client_id": "CID-1", "client_secret": "SECRET-2"}, status=201)
        self.tools = tools if tools is not None else [
            {"name": "get-holdings"}, {"name": "place_order"}, {"name": "get_quotes"}]
        self.call_result = call_result if call_result is not None else {
            "content": [{"type": "text", "text": json.dumps({"holdings": [
                {"symbol": "SECRET-VALUE-42", "quantity": 7, "account_id": "ACCT-99"},
                {"symbol": "OTHER-VALUE", "quantity": 1, "account_id": "ACCT-99"},
            ]})}]}
        self.mcp_ctype = mcp_ctype
        self.session_id = session_id
        self.calls = []

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, dict(headers), body))
        if url.endswith("/.well-known/oauth-authorization-server"):
            return as_json(self.meta)
        if url.endswith("/register"):
            return self.reg
        if url.endswith("/token"):
            return as_json({"access_token": "TOKEN-XYZ", "token_type": "bearer"})
        if url == spike.MCP_URL:
            msg = json.loads(body)
            if "id" not in msg:
                return 202, {}, b""
            method_name = msg["method"]
            if method_name == "initialize":
                result = {"protocolVersion": spike.PROTOCOL_VERSION, "capabilities": {}}
            elif method_name == "tools/list":
                result = {"tools": self.tools}
            elif method_name == "tools/call":
                result = self.call_result
            else:
                return 404, {}, b""
            reply = {"jsonrpc": "2.0", "id": msg["id"], "result": result}
            hdrs = {"content-type": self.mcp_ctype}
            if self.session_id and method_name == "initialize":
                hdrs["mcp-session-id"] = self.session_id
            if self.mcp_ctype == "text/event-stream":
                payload = f"event: message\ndata: {json.dumps(reply)}\n\n".encode()
            else:
                payload = json.dumps(reply).encode()
            return 200, hdrs, payload
        return 404, {}, b""

    def posts_to_mcp(self):
        return [c for c in self.calls if c[1] == spike.MCP_URL]


class FakeCallback:
    """Replaces the local callback server: hands back a code without binding a port."""

    def __init__(self, state):
        self.state = state
        self.closed = False

    def wait(self, timeout):
        return "AUTH-CODE"

    def close(self):
        self.closed = True


def make_args(*extra):
    return spike.parse_args(list(extra))


def run_fake(server, *extra):
    lines, opened = [], []
    code = spike.run(make_args(*extra), transport=server,
                     open_browser=opened.append, make_callback=FakeCallback,
                     out=lines.append)
    return code, lines, opened


# ---- endpoint host check -------------------------------------------------

@pytest.mark.parametrize("url", [
    "https://mcp.upstox.com/mcp",
    "https://mcp.upstox.com/.well-known/oauth-authorization-server",
    "https://MCP.upstox.com/token",
])
def test_host_check_accepts_upstox_https(url):
    assert spike.check_url(url) == url


@pytest.mark.parametrize("url", [
    "http://mcp.upstox.com/mcp",
    "https://evil.example/mcp",
    "https://mcp.upstox.com.evil.example/mcp",
    "https://mcp.upstox.com@evil.example/mcp",
    "https://mcp.upstox.com:8443/mcp",
    "ftp://mcp.upstox.com/mcp",
    "",
    None,
])
def test_host_check_refuses_everything_else(url):
    with pytest.raises(spike.SpikeError) as info:
        spike.check_url(url)
    assert info.value.step == "host check"


def test_metadata_pointing_elsewhere_is_refused_before_any_further_call():
    server = FakeServer(meta=dict(META, token_endpoint="https://evil.example/token"))
    with pytest.raises(spike.SpikeError) as info:
        spike.fetch_metadata(spike.Client(server))
    assert info.value.step == "host check"
    assert len(server.calls) == 1  # only the metadata GET


def test_client_never_sends_to_a_foreign_host():
    server = FakeServer()
    with pytest.raises(spike.SpikeError):
        spike.Client(server).request("probe", "GET", "https://evil.example/", {}, None)
    assert server.calls == []


def test_redirects_are_refused_not_followed():
    def redirecting(method, url, headers, body):
        return 302, {"location": "https://evil.example/steal"}, b""
    with pytest.raises(spike.SpikeError) as info:
        spike.Client(redirecting).request("token", "POST", spike.TOKEN_URL, {}, b"x")
    assert info.value.status == 302


def test_no_redirect_handler_returns_none_so_urllib_does_not_follow():
    handler = spike._NoRedirect()
    req = urllib.request.Request(spike.MCP_URL)
    assert handler.redirect_request(req, None, 302, "Found", {}, "https://evil.example/") is None


# ---- tool allow-list -----------------------------------------------------

@pytest.mark.parametrize("name, allowed", [
    ("get-holdings", True),
    ("Portfolio_Holdings", True),
    ("holdings_list", True),
    ("place_order", False),
    ("modify_holding", False),
    ("cancel_holding", False),
    ("exit_holding", False),
    ("convert_holdings", False),
    ("create_holding", False),
    ("delete_holding", False),
    ("update_holding", False),
    ("get_positions", False),
    ("get_quotes", False),
    ("get_orders", False),
])
def test_tool_allow_list(name, allowed):
    assert spike.is_holdings_tool(name) is allowed


def test_disallowed_tool_is_never_called():
    server = FakeServer()
    session = spike.McpSession(spike.Client(server), "TOKEN-XYZ")
    session.initialize()
    with pytest.raises(spike.SpikeError) as info:
        session.call_holdings("place_order")
    assert info.value.step == "tool allow-list"
    assert not any(json.loads(c[3]).get("method") == "tools/call" for c in server.posts_to_mcp())


def test_no_holdings_tool_stops_after_listing_names():
    server = FakeServer(tools=[{"name": "place_order"}, {"name": "get_quotes"}])
    code, lines, _ = run_fake(server)
    assert code == 1
    assert any("place_order" in line for line in lines)
    assert not any(json.loads(c[3]).get("method") == "tools/call"
                   for c in server.posts_to_mcp() if c[3])


# ---- output: no values by default ----------------------------------------

def test_output_hides_values_and_account_ids_by_default():
    rows = [{"symbol": "SECRET-VALUE-42", "quantity": 7, "account_id": "ACCT-99"},
            {"symbol": "OTHER-VALUE", "quantity": 1, "account_id": "ACCT-99"}]
    text = "\n".join(spike.format_report(rows, show=False))
    assert "holdings: 2" in text
    assert "fields: account_id, quantity, symbol" in text
    for secret in ("SECRET-VALUE-42", "OTHER-VALUE", "ACCT-99", "7"):
        assert secret not in text


def test_show_prints_values_with_a_warning_line():
    rows = [{"symbol": "SECRET-VALUE-42", "quantity": 7}]
    text = "\n".join(spike.format_report(rows, show=True))
    assert "SECRET-VALUE-42" in text
    assert "do not paste" in text.lower()


def test_full_run_output_holds_no_tokens_or_secrets_by_default():
    server = FakeServer()
    code, lines, _ = run_fake(server)
    assert code == 0
    text = "\n".join(lines)
    # The printed sign-in URL carries the public client id and the state; secrets, tokens and values must not appear.
    for secret in ("TOKEN-XYZ", "SECRET-2", "SECRET-VALUE-42", "ACCT-99", "AUTH-CODE"):
        assert secret not in text
    assert "holdings: 2" in text
    assert "fields: account_id, quantity, symbol" in text


def test_extract_holdings_from_structured_content():
    rows = spike.extract_holdings({"structuredContent": {"holdings": [{"a": 1}]}})
    assert rows == [{"a": 1}]


def test_extract_holdings_empty_list_is_zero_holdings():
    rows = spike.extract_holdings({"content": [{"type": "text", "text": "[]"}]})
    assert rows == []


def test_extract_holdings_error_result_is_refused():
    with pytest.raises(spike.SpikeError) as info:
        spike.extract_holdings({"isError": True, "content": []})
    assert info.value.step == "tools/call"


# ---- callback state --------------------------------------------------------

def test_validate_callback_accepts_matching_state():
    assert spike.validate_callback({"code": "abc", "state": "S1"}, "S1") == "abc"


def test_validate_callback_rejects_state_mismatch():
    with pytest.raises(spike.SpikeError) as info:
        spike.validate_callback({"code": "abc", "state": "WRONG"}, "S1")
    assert info.value.step == "state check"


def test_validate_callback_rejects_missing_state_and_non_ascii_state():
    with pytest.raises(spike.SpikeError):
        spike.validate_callback({"code": "abc"}, "S1")
    with pytest.raises(spike.SpikeError):
        spike.validate_callback({"code": "abc", "state": "S\u00e9"}, "S1")


def _hit_callback(port, query):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        opener.open(f"http://127.0.0.1:{port}/callback?{query}", timeout=5).read()
    except urllib.error.HTTPError:
        pass


def test_callback_server_rejects_wrong_state_over_loopback():
    server = spike.CallbackServer("EXPECTED", port=0)
    port = server.port
    t = threading.Thread(target=_hit_callback, args=(port, "code=x&state=BAD"))
    t.start()
    try:
        with pytest.raises(spike.SpikeError) as info:
            server.wait(timeout=5)
    finally:
        t.join(5)
        server.close()
    assert info.value.step == "state check"


def test_callback_server_accepts_right_state_over_loopback():
    server = spike.CallbackServer("EXPECTED", port=0)
    port = server.port
    t = threading.Thread(target=_hit_callback, args=(port, "code=THE-CODE&state=EXPECTED"))
    t.start()
    try:
        assert server.wait(timeout=5) == "THE-CODE"
    finally:
        t.join(5)
        server.close()


def test_callback_server_times_out():
    server = spike.CallbackServer("EXPECTED", port=0)
    try:
        with pytest.raises(spike.SpikeError) as info:
            server.wait(timeout=0.2)
    finally:
        server.close()
    assert info.value.step == "callback timeout"


def test_callback_server_binds_loopback_only():
    server = spike.CallbackServer("EXPECTED", port=0)
    try:
        assert server.server_address[0] == "127.0.0.1"
    finally:
        server.close()


# ---- PKCE and authorize URL ------------------------------------------------

def test_pkce_s256_matches_rfc7636_example():
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert spike.s256_challenge(verifier) == expected == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


def test_pkce_verifier_length_is_within_spec():
    verifier, challenge = spike.make_pkce()
    assert 43 <= len(verifier) <= 128
    assert spike.s256_challenge(verifier) == challenge


# ---- reply parsing ---------------------------------------------------------

def test_parse_sse_multiline_data_comments_and_crlf():
    text = (": keep-alive\r\n"
            "event: message\r\n"
            "data: {\"jsonrpc\":\"2.0\",\r\n"
            "data: \"id\":1,\"result\":{}}\r\n"
            "\r\n"
            "data: {\"jsonrpc\":\"2.0\",\"id\":2,\"result\":{\"ok\":true}}\r\n")
    msgs = spike.parse_sse(text)
    assert msgs == [{"jsonrpc": "2.0", "id": 1, "result": {}},
                    {"jsonrpc": "2.0", "id": 2, "result": {"ok": True}}]


def test_parse_reply_json_and_event_stream():
    assert spike.parse_reply("application/json; charset=utf-8", b'{"id":3,"result":{}}', "s") == [
        {"id": 3, "result": {}}]
    assert spike.parse_reply("text/event-stream", b'data: {"id":4,"result":{}}\n\n', "s") == [
        {"id": 4, "result": {}}]


def test_parse_reply_unknown_content_type_is_refused():
    with pytest.raises(spike.SpikeError):
        spike.parse_reply("text/html", b"<html>", "tools/list")


def test_event_stream_reply_end_to_end():
    server = FakeServer(mcp_ctype="text/event-stream")
    code, lines, _ = run_fake(server)
    assert code == 0
    assert "holdings: 2" in "\n".join(lines)


# ---- session headers -------------------------------------------------------

def test_session_id_and_protocol_version_are_sent_back():
    server = FakeServer(session_id="SESS-7")
    session = spike.McpSession(spike.Client(server), "TOKEN-XYZ")
    session.initialize()
    session.notify("initialized", "notifications/initialized")
    session.list_tools()
    later = [c for c in server.posts_to_mcp() if json.loads(c[3]).get("method") != "initialize"]
    assert later and all(c[2].get("Mcp-Session-Id") == "SESS-7" for c in later)
    assert all(c[2].get("MCP-Protocol-Version") == spike.PROTOCOL_VERSION for c in later)
    assert all(c[2].get("Authorization") == "Bearer TOKEN-XYZ" for c in later)


# ---- registration ----------------------------------------------------------

def test_register_only_accepted_prints_no_secret_and_opens_no_browser():
    server = FakeServer()
    lines, opened = [], []
    code = spike.run(make_args("--register-only"), transport=server,
                     open_browser=opened.append, make_callback=FakeCallback, out=lines.append)
    assert code == 0
    assert lines == ["registration accepted"]
    assert opened == []
    assert not any(c[1] == spike.TOKEN_URL for c in server.calls)


def test_register_only_refused_prints_short_error_code_only():
    server = FakeServer(reg=as_json({"error": "invalid_redirect_uri"}, status=400))
    code, lines, _ = run_fake(server, "--register-only")
    assert code == 1
    assert lines == ["registration refused (HTTP 400): invalid_redirect_uri"]


def test_register_error_that_is_not_a_short_code_is_not_printed():
    server = FakeServer(reg=as_json({"error": "<b>Bad \u201cquote\u201d with spaces and a long tail</b>"}, status=400))
    code, lines, _ = run_fake(server, "--register-only")
    assert code == 1
    assert lines == ["registration refused (HTTP 400)"]


def test_registration_body_asks_for_public_client_and_our_redirect():
    server = FakeServer()
    run_fake(server, "--register-only")
    reg_call = next(c for c in server.calls if c[1].endswith("/register"))
    body = json.loads(reg_call[3])
    assert body["client_name"] == "Friday"
    assert body["redirect_uris"] == ["http://127.0.0.1:8797/callback"]
    assert body["token_endpoint_auth_method"] == "none"
    assert body["grant_types"] == ["authorization_code", "refresh_token"]
    assert body["response_types"] == ["code"]


def test_full_flow_sends_pkce_and_exchanges_code_once():
    server = FakeServer()
    code, _, opened = run_fake(server)
    assert code == 0
    url = opened[0]
    assert "code_challenge_method=S256" in url
    assert "response_type=code" in url
    token_call = next(c for c in server.calls if c[1].endswith("/token"))
    form = dict(item.split("=", 1) for item in token_call[3].decode().split("&"))
    assert form["code"] == "AUTH-CODE"
    assert "code_verifier" in form and form["client_secret"] == "SECRET-2"


# ---- holdings parsing ------------------------------------------------------

def test_failure_message_names_step_and_status_only():
    server = FakeServer(meta=dict(META, token_endpoint="https://evil.example/token"))
    code, lines, _ = run_fake(server)
    assert code == 1
    assert len(lines) == 1
    assert lines[0].startswith("failed at step host check")
    assert "evil" not in lines[0]


def test_every_request_names_the_app():
    """Upstox answers 403 to Python's default User-Agent; the app says its own name."""
    import upstox_mcp_spike as spike
    seen = {}

    def transport(method, url, headers, body):
        seen.update(headers)
        return 200, {}, b"{}"

    spike.Client(transport).request("step", "GET", spike.METADATA_URL, {"Accept": "application/json"})
    assert seen["User-Agent"] == "Friday/1.0"


def test_sign_in_port_is_not_fridays_own():
    """Friday's server holds 8765, so the callback needs another port."""
    import upstox_mcp_spike as spike
    assert spike.REDIRECT_PORT == 8797
    assert spike.REDIRECT_URI == "http://127.0.0.1:8797/callback"


def test_zerodha_uses_its_own_host_and_no_refresh_grant(monkeypatch):
    import upstox_mcp_spike as spike
    for name in ("HOST", "ISSUER", "METADATA_URL", "MCP_URL", "GRANT_TYPES", "HOLDINGS_CALL"):
        monkeypatch.setattr(spike, name, getattr(spike, name))      # restored after the test
    spike.set_broker("zerodha")
    assert spike.MCP_URL == "https://mcp.kite.trade/mcp"
    assert spike.GRANT_TYPES == ["authorization_code"]
    spike.check_url("https://mcp.kite.trade/register")
    with pytest.raises(spike.SpikeError):
        spike.check_url("https://mcp.upstox.com/register")


def test_equity_holdings_tool_is_preferred_over_mutual_funds():
    import upstox_mcp_spike as spike
    assert spike.pick_holdings_tool(["get-mf-holdings", "get-holdings"]) == "get-holdings"
    assert spike.pick_holdings_tool(["get-mf-holdings", "place-order"]) is None


@pytest.mark.parametrize("broker, tool, arguments", [
    ("upstox", "get-holdings", {}),
    ("zerodha", "portfolio", {"mode": "holdings", "type": "full", "limit": 500}),
])
def test_each_broker_has_one_fixed_holdings_call(monkeypatch, broker, tool, arguments):
    import upstox_mcp_spike as spike
    for name in ("HOST", "ISSUER", "METADATA_URL", "MCP_URL", "GRANT_TYPES", "HOLDINGS_CALL"):
        monkeypatch.setattr(spike, name, getattr(spike, name))
    spike.set_broker(broker)
    assert spike.pick_holdings_tool(["alerts", "gtt", "orders", "get-order-book", tool]) == tool
    sent = []
    session = spike.McpSession(client=None, token="t")
    monkeypatch.setattr(session, "_rpc", lambda step, method, params: sent.append(params) or
                        {"structuredContent": {"data": []}})
    session.call_holdings(tool)
    assert sent == [{"name": tool, "arguments": arguments}]
    for other in ("orders", "gtt", "alerts"):
        with pytest.raises(spike.SpikeError):
            session.call_holdings(other)
