"""Live spike for the broker quote tools. Run by hand, from phase1, once the user is ready to sign in:

    .venv\\Scripts\\python.exe spikes\\broker_tools_spike.py upstox
    .venv\\Scripts\\python.exe spikes\\broker_tools_spike.py zerodha
    .venv\\Scripts\\python.exe spikes\\broker_tools_spike.py both     (Upstox, then Zerodha; a failed one does not stop the other)

Signs in through the browser (brokers._sign_in), then lists every tool with its name, description and input schema
(all pages of tools/list). It calls only Zerodha's market tool in quote mode, or a price tool (a name with "ltp" or "quote", and none of order, place,
modify, cancel, gtt, alert), once, for the single public company BEL. It never calls a holdings, portfolio, profile,
funds or order tool, saves nothing, and never prints the token or the client secret. Errors show the step, the status
and the exception type only.
"""

import argparse
import json
import sys
import webbrowser
from pathlib import Path

PHASE1 = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PHASE1))

import brokers  # noqa: E402

BEL_INSTRUMENT = {"upstox": "NSE_EQ|INE263A01024", "zerodha": "NSE:BEL"}
EXCLUDED = ("order", "place", "modify", "cancel", "gtt", "alert")
MAX_PAGES = 50


def _is_price_tool(name):
    lower = name.lower()
    return ("ltp" in lower or "quote" in lower) and not any(word in lower for word in EXCLUDED)


def _arguments(schema, instrument):
    """Fills every instrument or symbol argument of the schema with BEL; an array argument gets a list."""
    arguments = {}
    properties = schema.get("properties", {}) if isinstance(schema, dict) else {}
    for name, spec in properties.items():
        lower = name.lower()
        if "instrument" in lower or "symbol" in lower:
            array = isinstance(spec, dict) and spec.get("type") == "array"
            arguments[name] = [instrument] if array else instrument
    return arguments


def _all_tools(session):
    tools, cursor = [], None
    for _ in range(MAX_PAGES):
        params = {"cursor": cursor} if cursor else {}
        result = session._rpc("tools/list", "tools/list", params)
        page = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(page, list):
            raise brokers.BrokerError("tools/list")
        tools.extend(t for t in page if isinstance(t, dict) and isinstance(t.get("name"), str))
        cursor = result.get("nextCursor") if isinstance(result, dict) else None
        if not isinstance(cursor, str) or not cursor:
            return tools
    raise brokers.BrokerError("tools/list")


def run(key, quote_only=False):
    cfg = brokers.BROKERS[key]
    print(f"== {cfg.name}: sign-in in the browser")
    token = brokers._sign_in(cfg, webbrowser.open, brokers.CALLBACK_TIMEOUT, brokers.urllib_transport,
                             brokers.CallbackServer)
    session = brokers.McpSession(brokers.Client(brokers.urllib_transport, cfg.host), token, cfg)
    session.initialize()
    session.notify("notifications/initialized")
    tools = _all_tools(session)
    print(f"-- {len(tools)} tools")
    for tool in tools:
        print(f"* {tool['name']}")
        if not quote_only:
            print(f"  description: {tool.get('description', '')}")
            print(f"  inputSchema: {json.dumps(tool.get('inputSchema', {}), ensure_ascii=False)}")
    # Zerodha's price read is one mode of its "market" tool: called for BEL only, with this fixed mode.
    if key == "zerodha" and any(tool["name"] == "market" for tool in tools):
        arguments = {"mode": "quote", "instruments": [BEL_INSTRUMENT[key]]}
        reply = session._rpc("tools/call", "tools/call", {"name": "market", "arguments": arguments})
        print(f"-- market mode=quote for BEL")
        print(json.dumps(reply, ensure_ascii=False, indent=2))
    for tool in tools:
        if not _is_price_tool(tool["name"]):
            continue
        schema = tool.get("inputSchema", {})
        arguments = _arguments(schema, BEL_INSTRUMENT[key])
        print(f"-- price tool {tool['name']}: inputSchema printed above; calling once for BEL with {sorted(arguments)}")
        reply = session._rpc("tools/call", "tools/call", {"name": tool["name"], "arguments": arguments})
        print(json.dumps(reply, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("broker", choices=["upstox", "zerodha", "both"])
    parser.add_argument("--quote-only", action="store_true", help="print tool names only, then the price call")
    args = parser.parse_args()
    keys = ["upstox", "zerodha"] if args.broker == "both" else [args.broker]
    for key in keys:
        try:
            run(key, args.quote_only)
        except brokers.BrokerError as error:
            print(f"!! {brokers.BROKERS[key].name}: step={error.step} status={error.status} type={type(error).__name__}"
                  f" kind={error.kind}")
        except Exception as error:   # noqa: BLE001 - print the type only, never the text
            print(f"!! {brokers.BROKERS[key].name}: type={type(error).__name__}")


if __name__ == "__main__":
    main()
