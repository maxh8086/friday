"""Broker reads as sentences. All data is made up, in the shapes the owner's field-name run and Upstox's API
documents give."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
from brokers import Read                          # noqa: E402
from broker_answers import Unreadable, answer     # noqa: E402


def read(*pages, complete=True):
    return Read(list(pages), complete)


def up(data):
    return {"status": "success", "data": data}


def zd(data):
    return {"data": data, "pagination": {"has_more": False}}


def test_upstox_funds():
    got = answer("Upstox", "funds", read(up({"equity": {"available_margin": 150000.5, "used_margin": 2000},
                                             "commodity": {"available_margin": 0, "used_margin": 0}})), False)
    assert got.total == "Upstox: ₹1,50,000.50 available, ₹2,000.00 margin used." and got.rows == []


def test_zerodha_funds_add_commodity_when_there_is_any():
    page = {"equity": {"available": {"live_balance": 500}, "utilised": {"debits": 20}},
            "commodity": {"available": {"live_balance": 100}, "utilised": {"debits": 0}}}
    got = answer("Zerodha", "funds", read(page), False)
    assert got.total == "Zerodha: ₹500.00 available, ₹20.00 margin used."
    assert got.rows == ["Commodity: ₹100.00 available, ₹0.00 margin used"]


def position(symbol, qty, last, pnl, view="net"):
    return {"tradingsymbol": symbol, "quantity": qty, "average_price": 100, "last_price": last, "pnl": pnl,
            "view": view}


def test_positions_total_the_open_net_ones_and_name_the_three_largest():
    rows = [position("A", 1, 10, 5), position("B", 10, 100, -50), position("C", -5, 100, 20),
            position("D", 2, 100, 1), position("E", 0, 100, 999), position("B", 10, 100, -50, view="day")]
    got = answer("Zerodha", "positions", read(zd(rows)), False)
    assert got.total == "Zerodha: 4 open positions, loss ₹24.00."
    assert [r.split(":")[0] for r in got.rows] == ["B", "C", "D"]
    assert len(got.shown) == 4 and "E" not in " ".join(got.shown)


def order(status, symbol, when, price=400, reason=""):
    return {"order_timestamp": when, "transaction_type": "BUY", "trading_symbol": symbol, "quantity": 10,
            "price": price, "average_price": 0, "status": status, "status_message": reason}


def test_orders_are_counted_and_rejected_and_waiting_come_first():
    rows = [order("complete", "A", "2027-01-01 09:20:00"), order("open", "B", "2027-01-01 10:00:00"),
            order("rejected", "C", "2027-01-01 09:30:00", reason="margin short"),
            order("complete", "D", "2027-01-01 11:00:00", price=0)]
    got = answer("Upstox", "orders", read(up(rows)), False)
    assert got.total == "Upstox: 4 orders today: 2 done, 1 waiting, 1 rejected."
    assert got.rows[0] == "09:30 BUY 10 C at ₹400.00, rejected: margin short"
    assert got.rows[1].startswith("10:00 BUY 10 B") and len(got.rows) == 3
    assert "at market" in got.shown[2]


def test_trades_newest_first():
    rows = [{"order_timestamp": "2027-01-01 09:00:00", "transaction_type": "SELL", "tradingsymbol": "A",
             "quantity": 1, "average_price": 10},
            {"order_timestamp": "2027-01-01 10:00:00", "transaction_type": "BUY", "tradingsymbol": "B",
             "quantity": 2, "average_price": 20}]
    got = answer("Zerodha", "trades", read(zd(rows)), False)
    assert got.total == "Zerodha: 2 trades today." and got.rows[0] == "10:00 BUY 2 B at ₹20.00"


def test_mutual_funds_total_value_and_profit():
    rows = [{"fund": "Small", "quantity": 1, "last_price": 100, "pnl": -10},
            {"fund": "Big", "quantity": 10.5, "last_price": 100, "pnl": 60}]
    got = answer("Upstox", "mf_holdings", read(up(rows)), False)
    assert got.total == "Upstox mutual funds: value ₹1,150.00, profit ₹50.00."
    assert got.rows[0] == "Big: 10.5 units, ₹1,050.00, profit ₹60.00"


def test_mf_orders_and_sips():
    orders = [{"fund": "F", "amount": 500, "status": "COMPLETED", "order_timestamp": "2027-01-01 09:00:00"}]
    assert answer("Upstox", "mf_orders", read(up(orders)), False).rows == ["F: ₹500.00, COMPLETED, 2027-01-01"]
    sips = [{"fund": "Later", "status": "ACTIVE", "instalment_amount": 500, "next_instalment": "2027-02-05"},
            {"fund": "Paused", "status": "PAUSED", "instalment_amount": 100, "next_instalment": ""},
            {"fund": "Soon", "status": "ACTIVE", "instalment_amount": 1000, "next_instalment": "2027-01-05"}]
    got = answer("Upstox", "sips", read(up(sips)), False)
    assert got.total == "Upstox: 3 SIPs, 2 active."
    assert got.rows[0] == "Soon: ₹1,000.00, ACTIVE, next 2027-01-05" and got.rows[2] == "Paused: ₹100.00, PAUSED"


IPO = {"name": "Acme Limited", "minimum_price": 95, "maximum_price": 100, "bidding_end_date": "2027-01-06"}


def test_ipo_list_by_status():
    got = answer("Upstox", "ipos", read(up([IPO])), False)
    assert got.total == "Upstox: 1 IPO open." and got.rows == ["Acme Limited: ₹95.00 to ₹100.00, closes 2027-01-06"]
    assert answer("Upstox", "ipos", read(up([])), False, status="upcoming").total == "Upstox: no upcoming IPOs."


def test_one_ipo_leaves_out_dates_the_broker_does_not_give():
    got = answer("Upstox", "ipo", read(up({**IPO, "lot_size": 150,
                                           "timeline": {"allotment_date": "2027-01-08", "listing_date": ""}})), False)
    assert got.total == ("Acme Limited: ₹95.00 to ₹100.00, lot 150, closes 2027-01-06, "
                         "allotment 2027-01-08.")


def test_ipo_applications():
    rows = [{"symbol": "ACME", "status": "complete", "units_allotted": 150, "bids": [{"quantity": 150, "price": 100}]}]
    got = answer("Upstox", "ipo_applications", read(up(rows)), False)
    assert got.total == "Upstox: 1 IPO application."
    assert got.rows == ["ACME: bid 150 at ₹100.00, complete, 150 allotted"]


def gtt(status, symbol, orders=()):
    return {"status": status, "condition": {"tradingsymbol": symbol, "trigger_values": [90, 120]},
            "orders": [{"quantity": 5, "status": s} for s in orders] or [{"quantity": 5, "status": ""}]}


def test_gtt_and_alerts():
    got = answer("Zerodha", "gtt", read(zd([gtt("triggered", "B", ["COMPLETE"]), gtt("active", "A")])), False)
    assert got.total == "Zerodha: 1 active GTT trigger, 1 triggered."
    assert got.rows == ["A: trigger ₹90.00 and ₹120.00, quantity 5, active",
                        "B: trigger ₹90.00 and ₹120.00, quantity 5, triggered, order complete"]
    alerts = {"alerts": [{"status": "enabled", "lhs_tradingsymbol": "A", "operator": ">=", "rhs_constant": 10}]}
    got = answer("Zerodha", "alerts", read(alerts), False)
    assert got.total == "Zerodha: 1 active alert." and got.rows == ["A at or above ₹10.00, enabled"]


@pytest.mark.parametrize("broker, page", [
    ("Upstox", up({"user_name": "A Person", "exchanges": ["NSE", "BSE"], "email": "x@y.z", "user_id": "ID9"})),
    ("Zerodha", {"user_name": "A Person", "exchanges": ["NSE", "BSE"], "email": "x@y.z", "user_id": "ID9"}),
])
def test_profile_says_name_and_exchanges_only(broker, page):
    got = answer(broker, "profile", read(page), False)
    assert got.total == f"{broker} profile: A Person. Exchanges: NSE, BSE."
    assert "x@y.z" not in str(got) and "ID9" not in str(got)


@pytest.mark.parametrize("topic, want", [
    ("positions", "Zerodha: no open positions."), ("orders", "Zerodha: no orders today."),
    ("trades", "Zerodha: no trades today."), ("mf_holdings", "Zerodha: no mutual funds."),
    ("gtt", "Zerodha: no GTT triggers."),
])
def test_empty_lists_are_said(topic, want):
    assert answer("Zerodha", topic, read(zd([])), False).total == want


def test_more_pages_left_says_at_least():
    got = answer("Upstox", "sips", read(up([{"fund": "F", "status": "ACTIVE", "instalment_amount": 1}]),
                                        complete=False), False)
    assert got.total.startswith("Upstox: at least 1 SIP")


def test_pages_are_added_together():
    row = {"order_timestamp": "2027-01-01 10:00:00", "transaction_type": "BUY", "tradingsymbol": "B",
           "quantity": 2, "average_price": 20}
    assert answer("Zerodha", "trades", read(zd([row]), zd([row])), False).total == "Zerodha: 2 trades today."


@pytest.mark.parametrize("topic, page", [
    ("funds", up({"equity": {"available_margin": "lots", "used_margin": 1}})),
    ("funds", up({})), ("funds", "text"),
    ("positions", up([{"trading_symbol": "A", "quantity": 1, "average_price": 1, "last_price": None, "pnl": 1}])),
    ("orders", {"status": "success"}), ("mf_holdings", up([{"quantity": 1, "last_price": 1, "pnl": 1}])),
    ("profile", up({"exchanges": ["NSE"]})),
])
def test_anything_unexpected_is_unreadable(topic, page):
    with pytest.raises(Unreadable):
        answer("Upstox", topic, read(page), False)


def test_hindi_totals():
    got = answer("Zerodha", "positions", read(zd([position("A", 1, 10, -5)])), True)
    assert got.total == "Zerodha: 1 पोजीशन खुली, घाटा ₹5.00।"
    assert answer("Zerodha", "orders", read(zd([])), True).total == "Zerodha: आज कोई ऑर्डर नहीं।"


def test_a_limit_order_without_a_price_is_never_said_as_at_market():
    row = order("open", "BEL", "2027-01-04 10:00:00")
    row.update(order_type="LIMIT", price=None)
    got = answer("Zerodha", "orders", read(zd([row])), False)
    assert "at market" not in got.shown[0] and "price not read" in got.shown[0]
