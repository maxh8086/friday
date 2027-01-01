"""Tests for brokers.py: sign-in and the one holdings read for Upstox and Zerodha. No network: every HTTP call goes to a
fake server, and the callback is faked."""

import base64
import hashlib
import json
import sys
import threading
import urllib.error
import urllib.request
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import brokers  # noqa: E402

UPSTOX_HOST = "mcp.upstox.com"
ZERODHA_HOST = "mcp.kite.trade"


def meta_for(host):
    base = f"https://{host}"
    return {
        "issuer": base,
        "authorization_endpoint": base + "/authorize",
        "token_endpoint": base + "/token",
        "registration_endpoint": base + "/register",
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
    }


def as_json(obj, status=200, ctype="application/json"):
    return status, {"content-type": ctype}, json.dumps(obj).encode()


class FakeServer:
    """Stands in for one broker's server and records every call it receives."""

    def __init__(self, host=UPSTOX_HOST, meta=None, reg=None, tools=None, call_results=None,
                 mcp_ctype="application/json", session_id=None, unauthorized=0):
        self.host = host
        self.mcp_url = f"https://{host}/mcp"
        self.meta = meta if meta is not None else meta_for(host)
        self.reg = reg if reg is not None else as_json({"client_id": "CID-1", "client_secret": "SECRET-2"}, status=201)
        self.tools = tools if tools is not None else [{"name": "get-holdings"}, {"name": "place_order"}]
        self.call_results = call_results if call_results is not None else [{"structuredContent": {"holdings": [
            {"trading_symbol": "SECRET-VALUE-42", "exchange": "NSE", "quantity": 7, "isin": "INE1"},
            {"trading_symbol": "OTHER-VALUE", "exchange": "NSE", "quantity": 1, "isin": "INE2"},
        ]}}]
        self.mcp_ctype = mcp_ctype
        self.session_id = session_id
        self.unauthorized = unauthorized      # the next this many tools/call answers get HTTP 401
        self.calls = []
        self.tokens_seen = []

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, dict(headers), body))
        if url.endswith("/.well-known/oauth-authorization-server"):
            return as_json(self.meta)
        if url.endswith("/register"):
            return self.reg
        if url.endswith("/token"):
            return as_json({"access_token": f"TOKEN-{len(self.tokens_seen) + 1}", "token_type": "bearer"})
        if url == self.mcp_url:
            msg = json.loads(body)
            if "id" not in msg:
                return 202, {}, b""
            self.tokens_seen.append(headers.get("Authorization"))
            name = msg["method"]
            if name == "initialize":
                result = {"protocolVersion": brokers.PROTOCOL_VERSION, "capabilities": {}}
            elif name == "tools/list":
                result = {"tools": self.tools}
            elif name == "tools/call":
                if self.unauthorized:
                    self.unauthorized -= 1
                    return 401, {}, b"no"
                index = min(sum(1 for c in self.calls if c[1] == self.mcp_url and b'"tools/call"' in c[3]) - 1,
                            len(self.call_results) - 1)
                result = self.call_results[index]
            else:
                return 404, {}, b""
            reply = {"jsonrpc": "2.0", "id": msg["id"], "result": result}
            hdrs = {"content-type": self.mcp_ctype}
            if self.session_id and name == "initialize":
                hdrs["mcp-session-id"] = self.session_id
            if self.mcp_ctype == "text/event-stream":
                payload = f"event: message\ndata: {json.dumps(reply)}\n\n".encode()
            else:
                payload = json.dumps(reply).encode()
            return 200, hdrs, payload
        return 404, {}, b""

    def mcp_posts(self):
        return [c for c in self.calls if c[1] == self.mcp_url and c[3]]

    def tool_calls(self):
        return [json.loads(c[3]) for c in self.mcp_posts() if json.loads(c[3]).get("method") == "tools/call"]


class FakeCallback:
    """Replaces the local callback server: hands back a code without binding a port."""

    def __init__(self, state=None):
        self.closed = False

    def wait(self, timeout):
        return "AUTH-CODE"

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def clean_memory():
    """Tokens and client ids live only in memory: each test starts with none."""
    for name in brokers.BROKERS:
        brokers.forget(name)
    yield
    for name in brokers.BROKERS:
        brokers.forget(name)


def fetch(server, broker="upstox", opened=None, timeout=5):
    opened = opened if opened is not None else []
    return brokers.fetch_holdings(broker, opened.append, timeout=timeout, transport=server,
                                  make_callback=FakeCallback)


# ---- endpoint host check -------------------------------------------------

@pytest.mark.parametrize("url", [
    "https://mcp.upstox.com/mcp",
    "https://mcp.upstox.com/.well-known/oauth-authorization-server",
    "https://MCP.upstox.com/token",
    "https://mcp.kite.trade/mcp",
])
def test_host_check_accepts_the_broker_https(url):
    host = "mcp.kite.trade" if "kite" in url else "mcp.upstox.com"
    assert brokers.check_url(url, host) == url


@pytest.mark.parametrize("url", [
    "http://mcp.upstox.com/mcp",
    "https://evil.example/mcp",
    "https://mcp.upstox.com.evil.example/mcp",
    "https://mcp.upstox.com@evil.example/mcp",
    "https://mcp.upstox.com:8443/mcp",
    "https://mcp.kite.trade/mcp",
    "ftp://mcp.upstox.com/mcp",
    "",
    None,
])
def test_host_check_refuses_everything_else(url):
    with pytest.raises(brokers.BrokerError) as info:
        brokers.check_url(url, "mcp.upstox.com")
    assert info.value.step == "host check"


def test_metadata_pointing_elsewhere_is_refused_before_any_further_call():
    server = FakeServer(meta=dict(meta_for(UPSTOX_HOST), token_endpoint="https://evil.example/token"))
    with pytest.raises(brokers.BrokerError) as info:
        fetch(server)
    assert info.value.step == "host check"
    assert len(server.calls) == 1  # only the metadata GET


def test_client_never_sends_to_a_foreign_host():
    server = FakeServer()
    with pytest.raises(brokers.BrokerError):
        brokers.Client(server, UPSTOX_HOST).request("probe", "GET", "https://evil.example/", {}, None)
    assert server.calls == []


def test_redirects_are_refused_not_followed():
    def redirecting(method, url, headers, body):
        return 302, {"location": "https://evil.example/steal"}, b""
    with pytest.raises(brokers.BrokerError) as info:
        brokers.Client(redirecting, UPSTOX_HOST).request("token", "POST", f"https://{UPSTOX_HOST}/token", {}, b"x")
    assert info.value.status == 302


def test_no_redirect_handler_returns_none_so_urllib_does_not_follow():
    handler = brokers._NoRedirect()
    req = urllib.request.Request(f"https://{UPSTOX_HOST}/mcp")
    assert handler.redirect_request(req, None, 302, "Found", {}, "https://evil.example/") is None


# ---- the one call per broker ---------------------------------------------

def test_disallowed_tool_is_never_called():
    server = FakeServer()
    session = brokers.McpSession(brokers.Client(server, UPSTOX_HOST), "TOKEN", brokers.BROKERS["upstox"])
    session.initialize()
    with pytest.raises(brokers.BrokerError) as info:
        session.call("place_order", {})
    assert info.value.step == "tool allow-list"
    assert server.tool_calls() == []


def test_only_get_holdings_is_called():
    server = FakeServer()
    fetch(server)
    names = [call["params"]["name"] for call in server.tool_calls()]
    assert names == ["get-holdings"]
    assert server.tool_calls()[0]["params"]["arguments"] == {}


@pytest.mark.parametrize("broker, tool, arguments", [
    ("upstox", "get-holdings", {}),
    ("zerodha", "portfolio", {"mode": "holdings", "type": "full", "limit": 500}),
])
def test_each_broker_has_one_fixed_holdings_call(broker, tool, arguments):
    cfg = brokers.BROKERS[broker]
    assert cfg.tool == tool
    assert cfg.arguments == arguments
    host = UPSTOX_HOST if broker == "upstox" else ZERODHA_HOST
    server = FakeServer(host=host, tools=[{"name": tool}, {"name": "place_order"}, {"name": "gtt"}],
                        call_results=[{"structuredContent": {"holdings": []}}])
    assert fetch(server, broker) == []
    assert [c["params"] for c in server.tool_calls()] == [{"name": tool, "arguments": arguments}]


def test_zerodha_uses_its_own_host_and_only_the_authorization_grant():
    assert brokers.BROKERS["zerodha"].host == "mcp.kite.trade"
    assert brokers.BROKERS["zerodha"].grant_types == ("authorization_code",)
    assert brokers.BROKERS["upstox"].grant_types == ("authorization_code", "refresh_token")


def test_zerodha_follows_has_more_with_from_and_nothing_else():
    server = FakeServer(host=ZERODHA_HOST, tools=[{"name": "portfolio"}], call_results=[
        {"structuredContent": {"data": [{"tradingsymbol": "AAA", "exchange": "NSE", "quantity": 1}],
                               "pagination": {"has_more": True}}},
        {"structuredContent": {"data": [{"tradingsymbol": "BBB", "exchange": "NSE", "quantity": 2}],
                               "pagination": {"has_more": False}}},
    ])
    rows = fetch(server, "zerodha")
    assert [r.symbol for r in rows] == ["NSE:AAA", "NSE:BBB"]
    calls = [c["params"] for c in server.tool_calls()]
    assert calls[0] == {"name": "portfolio", "arguments": {"mode": "holdings", "type": "full", "limit": 500}}
    assert calls[1] == {"name": "portfolio", "arguments": {"mode": "holdings", "type": "full", "limit": 500, "from": 1}}


def test_pagination_that_never_ends_is_stopped():
    server = FakeServer(host=ZERODHA_HOST, tools=[{"name": "portfolio"}], call_results=[
        {"structuredContent": {"data": [], "pagination": {"has_more": True}}}])
    with pytest.raises(brokers.BrokerError) as info:
        fetch(server, "zerodha")
    assert info.value.step == "pagination"


# ---- token reuse --------------------------------------------------------

def test_token_reused_then_sign_in_after_401():
    server = FakeServer(call_results=[{"structuredContent": {"holdings": []}}])
    opened = []
    fetch(server, opened=opened)
    assert len(opened) == 1                       # first use signs in
    fetch(server, opened=opened)
    assert len(opened) == 1                       # the live token is reused, no browser
    server.unauthorized = 1
    rows = fetch(server, opened=opened)
    assert rows == []
    assert len(opened) == 2                       # a 401 signs in once more, within the same read


def test_forget_drops_the_token():
    server = FakeServer(call_results=[{"structuredContent": {"holdings": []}}])
    opened = []
    fetch(server, opened=opened)
    brokers.forget("upstox")
    fetch(server, opened=opened)
    assert len(opened) == 2


# ---- rows ---------------------------------------------------------------

def test_row_mapping_upstox():
    raw = {"isin": "INE1", "trading_symbol": "BEL", "exchange": "NSE", "company_name": "Bharat Electronics",
           "quantity": 10, "t1_quantity": 2, "collateral_quantity": 3, "average_price": 2600.5}
    row = brokers.map_row("upstox", raw)
    assert row == brokers.Row(isin="INE1", symbol="NSE:BEL", company="Bharat Electronics", quantity=Decimal("10"),
                              t1=Decimal("2"), pledged=Decimal("3"), average=Decimal("2600.5"))


def test_row_mapping_zerodha_has_no_name_and_says_mtf_and_discrepancy():
    raw = {"isin": "INE2", "tradingsymbol": "TCS", "exchange": "BSE", "quantity": 5, "t1_quantity": 0,
           "collateral_quantity": 0, "average_price": 3000, "mtf": {"quantity": 4}, "discrepancy": True}
    row = brokers.map_row("zerodha", raw)
    assert row.symbol == "BOM:TCS"
    assert row.company == ""
    assert row.mtf == Decimal("4")
    assert row.discrepancy is True


def test_bad_symbol_row_is_reported():
    row = brokers.map_row("upstox", {"isin": "", "trading_symbol": "AB/CD", "exchange": "NSE",
                                     "company_name": "Odd Name", "quantity": 1})
    assert row.symbol == ""                       # no usable symbol: the caller lists it as skipped
    assert row.company == "Odd Name"


def test_unknown_exchange_gives_no_symbol():
    row = brokers.map_row("upstox", {"trading_symbol": "BEL", "exchange": "MCX", "quantity": 1})
    assert row.symbol == ""


@pytest.mark.parametrize("average", [0, None, "0"])
def test_average_zero_or_missing_is_none(average):
    raw = {"trading_symbol": "BEL", "exchange": "NSE", "quantity": 1, "average_price": average}
    assert brokers.map_row("upstox", raw).average is None


def test_bad_number_in_a_row_is_refused():
    with pytest.raises(brokers.BrokerError) as info:
        brokers.map_row("upstox", {"trading_symbol": "BEL", "exchange": "NSE", "quantity": "many"})
    assert info.value.step == "row parse"


def test_extract_page_structured_content():
    rows, more = brokers.extract_page({"structuredContent": {"holdings": [{"a": 1}]}})
    assert rows == [{"a": 1}] and more is False


def test_extract_page_empty_list_is_zero_holdings():
    rows, _ = brokers.extract_page({"content": [{"type": "text", "text": "[]"}]})
    assert rows == []


def test_extract_page_error_result_is_refused():
    with pytest.raises(brokers.BrokerError) as info:
        brokers.extract_page({"isError": True, "content": []})
    assert info.value.step == "tools/call"


def test_holdings_values_never_reach_the_error_text():
    server = FakeServer(call_results=[{"isError": True, "content": [{"type": "text", "text": "SECRET-VALUE-42"}]}])
    with pytest.raises(brokers.BrokerError) as info:
        fetch(server)
    assert "SECRET-VALUE-42" not in str(info.value)


# ---- callback state ------------------------------------------------------

def test_validate_callback_accepts_matching_state():
    assert brokers.validate_callback({"code": "abc", "state": "S1"}, "S1") == "abc"


def test_validate_callback_rejects_state_mismatch():
    with pytest.raises(brokers.BrokerError) as info:
        brokers.validate_callback({"code": "abc", "state": "WRONG"}, "S1")
    assert info.value.step == "state check"


def test_validate_callback_rejects_missing_state_and_non_ascii_state():
    with pytest.raises(brokers.BrokerError):
        brokers.validate_callback({"code": "abc"}, "S1")
    with pytest.raises(brokers.BrokerError):
        brokers.validate_callback({"code": "abc", "state": "S\u00e9"}, "S1")


def _hit_callback(port, query):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        opener.open(f"http://127.0.0.1:{port}/callback?{query}", timeout=5).read()
    except urllib.error.HTTPError:
        pass


def test_callback_server_rejects_wrong_state_over_loopback():
    server = brokers.CallbackServer("EXPECTED", port=0)
    t = threading.Thread(target=_hit_callback, args=(server.port, "code=x&state=BAD"))
    t.start()
    try:
        with pytest.raises(brokers.BrokerError) as info:
            server.wait(timeout=5)
    finally:
        t.join(5)
        server.close()
    assert info.value.step == "state check"


def test_callback_server_accepts_right_state_over_loopback():
    server = brokers.CallbackServer("EXPECTED", port=0)
    t = threading.Thread(target=_hit_callback, args=(server.port, "code=THE-CODE&state=EXPECTED"))
    t.start()
    try:
        assert server.wait(timeout=5) == "THE-CODE"
    finally:
        t.join(5)
        server.close()


def test_callback_server_times_out():
    server = brokers.CallbackServer("EXPECTED", port=0)
    try:
        with pytest.raises(brokers.BrokerError) as info:
            server.wait(timeout=0.2)
    finally:
        server.close()
    assert info.value.step == "callback timeout"


def test_callback_server_binds_loopback_only():
    server = brokers.CallbackServer("EXPECTED", port=0)
    try:
        assert server.server_address[0] == "127.0.0.1"
    finally:
        server.close()


def test_sign_in_port_is_not_fridays_own():
    assert brokers.REDIRECT_PORT == 8797
    assert brokers.REDIRECT_URI == "http://127.0.0.1:8797/callback"


# ---- PKCE and authorize URL ---------------------------------------------

def test_pkce_s256_matches_rfc7636_example():
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert brokers.s256_challenge(verifier) == expected == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


def test_pkce_verifier_length_is_within_spec():
    verifier, challenge = brokers.make_pkce()
    assert 43 <= len(verifier) <= 128
    assert brokers.s256_challenge(verifier) == challenge


def test_full_flow_sends_pkce_and_exchanges_code_once():
    server = FakeServer()
    opened = []
    rows = fetch(server, opened=opened)
    assert rows
    url = opened[0]
    assert "code_challenge_method=S256" in url and "response_type=code" in url
    token_call = next(c for c in server.calls if c[1].endswith("/token"))
    form = dict(item.split("=", 1) for item in token_call[3].decode().split("&"))
    assert form["code"] == "AUTH-CODE"
    assert "code_verifier" in form and form["client_secret"] == "SECRET-2"


def test_registration_body_asks_for_public_client_and_our_redirect():
    server = FakeServer(host=ZERODHA_HOST, tools=[{"name": "portfolio"}],
                        call_results=[{"structuredContent": {"data": []}}])
    fetch(server, "zerodha")
    reg_call = next(c for c in server.calls if c[1].endswith("/register"))
    body = json.loads(reg_call[3])
    assert body["client_name"] == "Friday"
    assert body["redirect_uris"] == ["http://127.0.0.1:8797/callback"]
    assert body["token_endpoint_auth_method"] == "none"
    assert body["grant_types"] == ["authorization_code"]
    assert body["response_types"] == ["code"]


def test_every_request_names_the_app():
    """Upstox answers 403 to Python's default User-Agent; the app says its own name."""
    seen = []

    def transport(method, url, headers, body):
        seen.append(headers.get("User-Agent"))
        return 200, {}, b"{}"

    brokers.Client(transport, UPSTOX_HOST).request("step", "GET", brokers.metadata_url(brokers.BROKERS["upstox"]), {})
    assert seen == ["Friday/1.0"]


# ---- reply parsing -------------------------------------------------------

def test_parse_sse_multiline_data_comments_and_crlf():
    text = (": keep-alive\r\n"
            "event: message\r\n"
            "data: {\"jsonrpc\":\"2.0\",\r\n"
            "data: \"id\":1,\"result\":{}}\r\n"
            "\r\n"
            "data: {\"jsonrpc\":\"2.0\",\"id\":2,\"result\":{\"ok\":true}}\r\n")
    assert brokers.parse_sse(text) == [{"jsonrpc": "2.0", "id": 1, "result": {}},
                                       {"jsonrpc": "2.0", "id": 2, "result": {"ok": True}}]


def test_parse_reply_json_and_event_stream():
    assert brokers.parse_reply("application/json; charset=utf-8", b'{"id":3,"result":{}}', "s") == [
        {"id": 3, "result": {}}]
    assert brokers.parse_reply("text/event-stream", b'data: {"id":4,"result":{}}\n\n', "s") == [
        {"id": 4, "result": {}}]


def test_parse_reply_unknown_content_type_is_refused():
    with pytest.raises(brokers.BrokerError):
        brokers.parse_reply("text/html", b"<html>", "tools/list")


def test_event_stream_reply_end_to_end():
    server = FakeServer(mcp_ctype="text/event-stream")
    assert len(fetch(server)) == 2


def test_session_id_and_protocol_version_are_sent_back():
    server = FakeServer(session_id="SESS-7")
    session = brokers.McpSession(brokers.Client(server, UPSTOX_HOST), "TOKEN", brokers.BROKERS["upstox"])
    session.initialize()
    session.notify("notifications/initialized")
    session.list_tools()
    later = [c for c in server.mcp_posts() if json.loads(c[3]).get("method") != "initialize"]
    assert later and all(c[2].get("Mcp-Session-Id") == "SESS-7" for c in later)
    assert all(c[2].get("MCP-Protocol-Version") == brokers.PROTOCOL_VERSION for c in later)
    assert all(c[2].get("Authorization") == "Bearer TOKEN" for c in later)


def test_tool_list_without_the_holdings_tool_is_refused():
    server = FakeServer(tools=[{"name": "place_order"}])
    with pytest.raises(brokers.BrokerError) as info:
        fetch(server)
    assert info.value.step == "holdings tool missing"
    assert server.tool_calls() == []


# ---- failures ------------------------------------------------------------

def test_failure_message_names_step_and_status_only():
    server = FakeServer(meta=dict(meta_for(UPSTOX_HOST), token_endpoint="https://evil.example/token"))
    with pytest.raises(brokers.BrokerError) as info:
        fetch(server)
    assert str(info.value) == "host check"
    assert "evil" not in str(info.value)


def test_unknown_broker_is_refused():
    with pytest.raises(brokers.BrokerError) as info:
        brokers.fetch_holdings("groww", lambda url: None, transport=FakeServer(), make_callback=FakeCallback)
    assert info.value.step == "unknown broker"


# ---- sign-in only (Task 5b): signs in, keeps the token in memory, reads nothing -----------------------------

@pytest.mark.parametrize("key, host", [("upstox", UPSTOX_HOST), ("zerodha", brokers.BROKERS["zerodha"].host)])
def test_sign_in_keeps_a_token_and_reads_nothing(key, host):
    server = FakeServer(host=host)
    opened = []
    brokers.sign_in(key, opened.append, transport=server, make_callback=FakeCallback)
    assert brokers.has_token(key)
    assert len(opened) == 1 and opened[0].startswith(f"https://{host}/")    # one browser open, for the sign-in
    assert server.mcp_posts() == []                                           # no holdings, no quote, no tool
    assert server.tool_calls() == []


def test_sign_in_for_an_unknown_broker_is_refused_before_any_call():
    server = FakeServer()
    with pytest.raises(brokers.BrokerError):
        brokers.sign_in("groww", lambda url: None, transport=server, make_callback=FakeCallback)
    assert server.calls == []


# ---- the allow-list for McpSession.call, and the Zerodha quote read ----------

ZERODHA_TOOLS = [{"name": "portfolio"}, {"name": "market"}, {"name": "orders"}, {"name": "gtt"},
                 {"name": "alerts"}, {"name": "place_order"}]
IST_OFFSET = __import__("datetime").timezone(__import__("datetime").timedelta(hours=5, minutes=30))


@pytest.mark.parametrize("name, arguments", [
    ("market", {"mode": "ltp", "instruments": ["NSE:BEL"]}),
    ("market", {"mode": "quote", "instruments": ["NSE:BEL"], "extra": 1}),
    ("market", {"mode": "quote", "instruments": "NSE:BEL"}),
    ("portfolio", {"mode": "positions", "type": "full", "limit": 500}),
    ("portfolio", {"mode": "holdings", "type": "full", "limit": 500, "extra": "x"}),
    ("orders", {}),
    ("gtt", {}),
    ("alerts", {}),
    ("place_order", {}),
])
def test_zerodha_calls_outside_the_allow_list_are_refused(name, arguments):
    server = FakeServer(host=ZERODHA_HOST, tools=ZERODHA_TOOLS)
    session = brokers.McpSession(brokers.Client(server, ZERODHA_HOST), "TOKEN", brokers.BROKERS["zerodha"])
    session.initialize()
    with pytest.raises(brokers.BrokerError) as info:
        session.call(name, arguments)
    assert info.value.step == "tool allow-list"
    assert server.tool_calls() == []


def test_upstox_has_no_quote_tool():
    server = FakeServer(host=UPSTOX_HOST)
    session = brokers.McpSession(brokers.Client(server, UPSTOX_HOST), "TOKEN", brokers.BROKERS["upstox"])
    session.initialize()
    with pytest.raises(brokers.BrokerError) as info:
        session.call("market", {"mode": "quote", "instruments": ["NSE:BEL"]})
    assert info.value.step == "tool allow-list"
    assert server.tool_calls() == []


def quote_doc(symbol="NSE:BEL", **over):
    row = {"timestamp": "2026-12-31T17:34:29+05:30", "last_price": 406.3,
           "last_trade_time": "2026-12-31T15:59:50+05:30",
           "ohlc": {"open": 401.2, "high": 406.3, "low": 394.2, "close": 401.2}, "net_change": 0}
    row.update(over)
    return {"data": {symbol: row}, "meta": {"request_id": "r"}}


def signed_in_zerodha():
    brokers._TOKENS["Zerodha"] = "TOKEN-Z"


def test_quotes_without_a_token_make_no_request():
    server = FakeServer(host=ZERODHA_HOST, tools=ZERODHA_TOOLS)
    assert brokers.fetch_quotes("zerodha", ["NSE:BEL"], transport=server) == {}
    assert server.calls == []


def test_quotes_only_for_zerodha():
    signed_in_zerodha()
    server = FakeServer(host=UPSTOX_HOST, tools=ZERODHA_TOOLS)
    assert brokers.fetch_quotes("upstox", ["NSE:BEL"], transport=server) == {}
    assert server.calls == []


def test_quote_call_sends_only_nse_symbols_and_reads_the_price():
    signed_in_zerodha()
    server = FakeServer(host=ZERODHA_HOST, tools=ZERODHA_TOOLS, call_results=[{"structuredContent": quote_doc()}])
    found = brokers.fetch_quotes("zerodha", ["NSE:BEL", "BOM:500049", "INDEXNSE:NIFTY_50"], transport=server)
    assert [c["params"] for c in server.tool_calls()] == [
        {"name": "market", "arguments": {"mode": "quote", "instruments": ["NSE:BEL"]}}]
    price, change, traded = found["NSE:BEL"]
    assert price == 406.3
    assert change == pytest.approx((406.3 - 401.2) / 401.2 * 100)
    assert traded == __import__("datetime").datetime(2026, 12, 31, 15, 59, 50, tzinfo=IST_OFFSET)
    assert set(found) == {"NSE:BEL"}


def test_quote_time_is_the_last_trade_time_not_the_timestamp():
    signed_in_zerodha()
    server = FakeServer(host=ZERODHA_HOST, tools=ZERODHA_TOOLS, call_results=[{"structuredContent": quote_doc()}])
    traded = brokers.fetch_quotes("zerodha", ["NSE:BEL"], transport=server)["NSE:BEL"][2]
    assert traded.hour == 15 and traded.minute == 59


def test_quote_reads_the_text_copy_when_structured_content_is_missing():
    import json as _json
    signed_in_zerodha()
    reply = {"content": [{"type": "text", "text": _json.dumps(quote_doc())}]}
    server = FakeServer(host=ZERODHA_HOST, tools=ZERODHA_TOOLS, call_results=[reply])
    assert brokers.fetch_quotes("zerodha", ["NSE:BEL"], transport=server)["NSE:BEL"][0] == 406.3


@pytest.mark.parametrize("over", [
    {"last_price": 0},
    {"last_price": -3.0},
    {"last_price": "406.3"},
    {"last_price": True},
    {"last_trade_time": "2026-12-31T15:59:50"},
    {"last_trade_time": "yesterday"},
    {"last_trade_time": None},
])
def test_quote_with_a_bad_price_or_time_is_left_out(over):
    signed_in_zerodha()
    server = FakeServer(host=ZERODHA_HOST, tools=ZERODHA_TOOLS,
                        call_results=[{"structuredContent": quote_doc(**over)}])
    assert brokers.fetch_quotes("zerodha", ["NSE:BEL"], transport=server) == {}


@pytest.mark.parametrize("ohlc, change", [
    ({"close": None}, None),
    ({"close": 0}, None),
    ({"close": -1.0}, None),
    ({}, None),
])
def test_change_is_none_when_the_previous_close_is_missing_or_not_positive(ohlc, change):
    signed_in_zerodha()
    server = FakeServer(host=ZERODHA_HOST, tools=ZERODHA_TOOLS,
                        call_results=[{"structuredContent": quote_doc(ohlc=ohlc)}])
    assert brokers.fetch_quotes("zerodha", ["NSE:BEL"], transport=server)["NSE:BEL"][1] is change


def test_quote_calls_are_at_most_500_symbols_each():
    signed_in_zerodha()
    symbols = [f"NSE:S{i}" for i in range(600)]
    server = FakeServer(host=ZERODHA_HOST, tools=ZERODHA_TOOLS,
                        call_results=[{"structuredContent": {"data": {}}}])
    brokers.fetch_quotes("zerodha", symbols, transport=server)
    sizes = [len(c["params"]["arguments"]["instruments"]) for c in server.tool_calls()]
    assert sizes == [500, 100]


def test_a_401_on_quotes_drops_the_token_and_signs_nothing_in():
    signed_in_zerodha()
    server = FakeServer(host=ZERODHA_HOST, tools=ZERODHA_TOOLS, unauthorized=1,
                        call_results=[{"structuredContent": quote_doc()}])
    with pytest.raises(brokers.BrokerError) as info:
        brokers.fetch_quotes("zerodha", ["NSE:BEL"], transport=server)
    assert info.value.status == 401
    assert not brokers.has_token("zerodha")
    assert [c[1] for c in server.calls if c[1].endswith("/token")] == []


# ---- the other reads (plan item P.6) --------------------------------------

def read(server, broker, topic, **kwargs):
    return brokers.fetch_read(broker, topic, lambda url: None, transport=server, make_callback=FakeCallback, **kwargs)


def read_server(broker, topic, results):
    tool = brokers.READS[(broker, topic)][0]
    host = UPSTOX_HOST if broker == "upstox" else ZERODHA_HOST
    tools = [{"name": tool}, {"name": "get-ipos"}]
    return FakeServer(host=host, tools=tools, call_results=results)


def sent(server):
    return [(c["params"]["name"], c["params"]["arguments"]) for c in server.tool_calls()]


@pytest.mark.parametrize("key", [k for k in brokers.READS if k[1] != "ipo"])
def test_every_read_sends_its_exact_call(key):
    server = read_server(*key, [{"structuredContent": {"data": []}}])
    got = read(server, *key)
    assert sent(server) == [brokers.READS[key]]
    assert got.pages == [{"data": []}] and got.complete


@pytest.mark.parametrize("broker, name, arguments", [
    ("zerodha", "orders", {"mode": "place"}), ("zerodha", "orders", {"mode": "modify"}),
    ("zerodha", "orders", {"mode": "cancel"}), ("zerodha", "orders", {"mode": "permissions"}),
    ("zerodha", "gtt", {"mode": "place"}), ("zerodha", "gtt", {"mode": "delete"}),
    ("zerodha", "alerts", {"mode": "create"}), ("zerodha", "alerts", {"mode": "delete"}),
    ("zerodha", "session", {"mode": "logout"}),
    ("zerodha", "orders", {"mode": "list", "limit": 500, "order_id": "1"}),
    ("zerodha", "orders", {"mode": "list", "limit": 500, "from": True}),
    ("zerodha", "orders", {"mode": "list", "limit": 500, "from": -1}),
    ("upstox", "get-ipos", {"status": "x", "records": 30}),
    ("upstox", "get-ipo-details", {"ipoId": "../a"}), ("upstox", "get-ipo-details", {}),
    ("upstox", "get-positions", {"segment": "SEC"}), ("upstox", "place-order", {}),
    ("zerodha", "get-positions", {}), ("upstox", "orders", {"mode": "list", "limit": 500}),
])
def test_refused_calls_send_nothing(broker, name, arguments):
    server = FakeServer()
    cfg = brokers.BROKERS[broker]
    session = brokers.McpSession(brokers.Client(server, cfg.host), "TOKEN", cfg)
    with pytest.raises(brokers.BrokerError) as error:
        session.call(name, arguments)
    assert error.value.step == "tool allow-list" and server.calls == []


def test_zerodha_pages_are_followed_until_there_are_no_more():
    first = {"structuredContent": {"data": [1], "pagination": {"has_more": True}}}
    last = {"structuredContent": {"data": [2], "pagination": {"has_more": False}}}
    server = read_server("zerodha", "orders", [first, last])
    got = read(server, "zerodha", "orders")
    assert [page["data"] for page in got.pages] == [[1], [2]] and got.complete
    assert sent(server)[1][1] == {"mode": "list", "limit": 500, "from": 500}


def test_upstox_full_page_asks_for_the_next_one():
    full = {"structuredContent": {"data": [{"n": i} for i in range(30)]}}
    last = {"structuredContent": {"data": [{"n": 30}]}}
    server = read_server("upstox", "sips", [full, last])
    got = read(server, "upstox", "sips")
    assert len(got.pages) == 2 and got.complete
    assert sent(server)[1][1] == {"records": 30, "page_number": 2}


def test_pages_stop_at_the_maximum_and_say_incomplete():
    more = {"structuredContent": {"data": [1], "pagination": {"has_more": True}}}
    got = read(read_server("zerodha", "orders", [more]), "zerodha", "orders")
    assert len(got.pages) == brokers.MAX_PAGES and not got.complete


def test_upcoming_ipos_are_asked_by_status():
    server = read_server("upstox", "ipos", [{"structuredContent": {"data": []}}])
    read(server, "upstox", "ipos", status="upcoming")
    assert sent(server) == [("get-ipos", {"status": "upcoming", "records": 30})]


def test_one_ipo_is_found_by_name_then_read_by_its_id():
    listed = {"structuredContent": {"data": [{"id": "acme-limited-ipo", "name": "Acme Limited"}]}}
    empty = {"structuredContent": {"data": []}}
    detail = {"structuredContent": {"data": {"lot_size": 10}}}
    server = read_server("upstox", "ipo", [listed, empty, detail])
    got = read(server, "upstox", "ipo", name="acme")
    assert sent(server)[-1] == ("get-ipo-details", {"ipoId": "acme-limited-ipo"})
    assert got.pages == [{"data": {"lot_size": 10}}]


@pytest.mark.parametrize("name", ["", "zzz"])
def test_an_ipo_name_that_finds_none_or_is_empty_reads_no_detail(name):
    listed = {"structuredContent": {"data": [{"id": "acme-ipo", "name": "Acme"}]}}
    server = read_server("upstox", "ipo", [listed])
    with pytest.raises(brokers.BrokerError) as error:
        read(server, "upstox", "ipo", name=name)
    assert error.value.step == "ipo name"
    assert "get-ipo-details" not in [tool for tool, _ in sent(server)]


def test_an_error_reply_is_an_error():
    server = read_server("upstox", "funds", [{"isError": True, "content": []}])
    with pytest.raises(brokers.BrokerError):
        read(server, "upstox", "funds")


def test_a_read_signs_in_once_more_after_401():
    server = read_server("upstox", "funds", [{"structuredContent": {"data": {}}}])
    read(server, "upstox", "funds")
    server.unauthorized = 1
    assert read(server, "upstox", "funds").pages == [{"data": {}}]
    assert server.tokens_seen[-1] != server.tokens_seen[0]
