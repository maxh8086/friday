"""Prints the SHAPE of each broker read: field names and value types, never a value. Run by hand, by the owner:

    .venv\\Scripts\\python.exe spikes\\broker_shape_spike.py both     (or upstox, or zerodha)

Signs in through the browser as broker_tools_spike.py does, then makes each read call once. It calls no tool that
places, changes or cancels anything (CALLS below is the whole list). Nothing is saved; no token or value is printed.
A key that is not a plain field name is printed as <key>. Errors show the step, status and exception type only.
"""

import argparse
import json
import re
import sys
import webbrowser
from pathlib import Path

PHASE1 = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PHASE1))

import brokers  # noqa: E402

FIELD = re.compile(r"[a-z][A-Za-z0-9_]{0,40}")

# (broker, topic, tool, arguments). "ipo" takes the id of the first IPO listed by "ipos".
CALLS = (
    ("upstox", "funds", "get-funds-margin", {}),
    ("upstox", "positions", "get-positions", {}),
    ("upstox", "mtf", "get-mtf-positions", {}),
    ("upstox", "orders", "get-order-book", {}),
    ("upstox", "trades", "get-trades", {}),
    ("upstox", "mf_holdings", "get-mf-holdings", {}),
    ("upstox", "mf_orders", "get-mf-order-book", {"records": 30}),
    ("upstox", "sips", "get-mf-sips", {"records": 30}),
    ("upstox", "ipos", "get-ipos", {"status": "open", "records": 30}),
    ("upstox", "ipo", "get-ipo-details", {}),
    ("upstox", "ipo_applications", "get-ipo-orders", {"records": 30}),
    ("upstox", "profile", "get-profile", {}),
    ("zerodha", "funds", "portfolio", {"mode": "margins"}),
    ("zerodha", "positions", "portfolio", {"mode": "positions", "limit": 500}),
    ("zerodha", "orders", "orders", {"mode": "list", "limit": 500}),
    ("zerodha", "trades", "orders", {"mode": "all_trades", "limit": 500}),
    ("zerodha", "mf_holdings", "mutual_funds", {"mode": "holdings"}),
    ("zerodha", "gtt", "gtt", {"mode": "list", "limit": 500}),
    ("zerodha", "alerts", "alerts", {"mode": "get"}),
    ("zerodha", "profile", "portfolio", {"mode": "profile"}),
)


def shape(value):
    if isinstance(value, dict):
        return {(key if isinstance(key, str) and FIELD.fullmatch(key) else "<key>"): shape(item)
                for key, item in value.items()}
    if isinstance(value, list):
        if not value:
            return []
        if all(isinstance(item, dict) for item in value):
            merged = {}
            for item in value:
                merged.update(shape(item))
            return [merged]
        return [shape(value[0])]
    return type(value).__name__


def document(result):
    """The data of a tools/call reply: structuredContent, else the text parsed as JSON, else the text. None on error."""
    if not isinstance(result, dict) or result.get("isError"):
        return None
    if "structuredContent" in result:
        return result["structuredContent"]
    for item in result.get("content") or []:
        if isinstance(item, dict) and isinstance(item.get("text"), str):
            try:
                return json.loads(item["text"])
            except ValueError:
                return item["text"]
    return None


def _first_ipo_id(doc):
    rows = brokers.find_rows(doc) or []
    for row in rows:
        if isinstance(row.get("id"), str):
            return row["id"]
    return None


def run(key):
    cfg = brokers.BROKERS[key]
    print(f"== {cfg.name}: sign-in in the browser", flush=True)
    token = brokers._sign_in(cfg, webbrowser.open, brokers.CALLBACK_TIMEOUT, brokers.urllib_transport,
                             brokers.CallbackServer)
    session = brokers.McpSession(brokers.Client(brokers.urllib_transport, cfg.host), token, cfg)
    session.initialize()
    session.notify("notifications/initialized")
    ipo_id = None
    for broker, topic, tool, arguments in CALLS:
        if broker != key:
            continue
        if topic == "ipo":
            if ipo_id is None:
                print("-- ipo: no open IPO to look up")
                continue
            arguments = {"ipoId": ipo_id}
        try:
            reply = session._rpc("tools/call", "tools/call", {"name": tool, "arguments": arguments})
            doc = document(reply)
            if topic == "ipos":
                ipo_id = _first_ipo_id(doc)
            shaped = "error reply" if doc is None else shape(doc)
            print(f"-- {topic} ({tool})")
            print(json.dumps(shaped, ensure_ascii=True))
        except brokers.BrokerError as error:
            print(f"!! {topic}: step={error.step} status={error.status} kind={error.kind}")
        except Exception as error:   # noqa: BLE001 - the type only, never the text
            print(f"!! {topic}: type={type(error).__name__}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("broker", choices=["upstox", "zerodha", "both"])
    args = parser.parse_args()
    for key in ["upstox", "zerodha"] if args.broker == "both" else [args.broker]:
        try:
            run(key)
        except brokers.BrokerError as error:
            print(f"!! {brokers.BROKERS[key].name}: step={error.step} status={error.status} kind={error.kind}")
        except Exception as error:   # noqa: BLE001
            print(f"!! {brokers.BROKERS[key].name}: type={type(error).__name__}")


if __name__ == "__main__":
    main()
