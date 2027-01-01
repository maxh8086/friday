"""
Broker reads as sentences (plan item P.6). Pure: nothing is fetched, stored or logged here, and no model sees any of it.

answer() returns the total (always said), at most three rows (said in "full") and every row (shown). A reply that does
not have the expected shape raises Unreadable: a missing or text amount is never read as zero.
"""

from dataclasses import dataclass
from decimal import Decimal

from portfolio_report import indian

SPOKEN_ROWS = 3


class Unreadable(Exception):
    pass


@dataclass(frozen=True)
class Answer:
    total: str
    rows: list
    shown: list


def _field(row, key):
    if not isinstance(row, dict) or key not in row:
        raise Unreadable(key)
    return row[key]


def _number(row, key):
    value = _field(row, key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Unreadable(key)
    number = Decimal(str(value))
    if not number.is_finite():
        raise Unreadable(key)
    return number


def _text(row, key):
    value = _field(row, key)
    if not isinstance(value, str) or not value.strip():
        raise Unreadable(key)
    return " ".join(value.split())


def _may(row, key):
    value = row.get(key) if isinstance(row, dict) else None
    return " ".join(value.split()) if isinstance(value, str) else ""


def _symbol(row):
    return _may(row, "trading_symbol") or _text(row, "tradingsymbol")


def _money(value):
    return f"₹{indian(value)}"


def _plain(number):
    return f"{number.normalize():f}"


def _gain(value, hindi):
    if hindi:
        return f"{'घाटा' if value < 0 else 'लाभ'} {_money(abs(value))}"
    return f"{'loss' if value < 0 else 'profit'} {_money(abs(value))}"


def _data(broker, page):
    """The part of a page that holds the answer: Upstox wraps everything in "data"; Zerodha does for lists."""
    if broker == "Upstox":
        return _field(page, "data")
    return page


def _rows(broker, topic, read):
    key = "alerts" if topic == "alerts" else "data"
    rows = []
    for page in read.pages:
        found = _field(page, key)
        if not isinstance(found, list) or not all(isinstance(row, dict) for row in found):
            raise Unreadable(key)
        rows.extend(found)
    return rows


def _count(number, one, many, read):
    least = "" if read.complete else "at least "
    return f"{least}{number} {one if number == 1 else many}"


def _hindi_count(number, word, read):
    return f"{'' if read.complete else 'कम से कम '}{number} {word}"


def _result(total, lines):
    return Answer(total, lines[:SPOKEN_ROWS], lines)


# ---- one function per topic: (broker, read, hindi) -------------------------

def _funds(broker, read, hindi):
    doc = _data(broker, read.pages[0])
    figures = {}
    for segment in ("equity", "commodity"):
        part = doc.get(segment) if isinstance(doc, dict) else None
        if part is None and segment == "commodity":
            continue
        if broker == "Upstox":
            figures[segment] = (_number(part, "available_margin"), _number(part, "used_margin"))
        else:
            figures[segment] = (_number(_field(part, "available"), "live_balance"),
                                _number(_field(part, "utilised"), "debits"))

    def line(values):
        if hindi:
            return f"{_money(values[0])} उपलब्ध, {_money(values[1])} मार्जिन इस्तेमाल"
        return f"{_money(values[0])} available, {_money(values[1])} margin used"

    total = f"{broker}: {line(figures['equity'])}{'।' if hindi else '.'}"
    rows = [f"Commodity: {line(figures['commodity'])}"] if any(figures.get("commodity", ())) else []
    return Answer(total, rows, rows)


def _positions(broker, read, hindi):
    held = []
    for row in _rows(broker, "positions", read):
        if row.get("view", "net") != "net":
            continue
        quantity = _number(row, "quantity")
        if quantity == 0:
            continue
        last = _number(row, "last_price")
        held.append((abs(quantity * last), _symbol(row), quantity, _number(row, "average_price"), last,
                     _number(row, "pnl")))
    if not held:
        return _result(f"{broker}: कोई खुली पोजीशन नहीं।" if hindi else f"{broker}: no open positions.", [])
    held.sort(key=lambda item: item[0], reverse=True)
    gain = _gain(sum(item[5] for item in held), hindi)
    total = (f"{broker}: {_hindi_count(len(held), 'पोजीशन खुली', read)}, {gain}।" if hindi
             else f"{broker}: {_count(len(held), 'open position', 'open positions', read)}, {gain}.")
    return _result(total, [f"{symbol}: {_plain(quantity)} at {_money(average)}, now {_money(last)}, {_gain(pnl, hindi)}"
                           for _, symbol, quantity, average, last, pnl in held])


def _when(row):
    stamp = _may(row, "order_timestamp") or _may(row, "fill_timestamp") or _may(row, "exchange_timestamp")
    return stamp, stamp[11:16] if len(stamp) >= 16 else stamp


def _price(row):
    for key in ("average_price", "price"):
        value = row.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            number = Decimal(str(value))
            if number.is_finite():
                return f"at {_money(number)}"
    if _may(row, "order_type").upper() == "LIMIT":
        return "price not read"
    return "at market"


def _trade_line(row):
    stamp, clock = _when(row)
    text = (f"{clock} {_text(row, 'transaction_type')} {_plain(_number(row, 'quantity'))} {_symbol(row)} "
            f"{_price(row)}")
    return stamp, text.strip()


def _orders(broker, read, hindi):
    found = []
    counts = {"done": 0, "waiting": 0, "rejected": 0, "cancelled": 0}
    for row in _rows(broker, "orders", read):
        status = _text(row, "status").lower()
        kind = ("done" if status in ("complete", "completed") else "rejected" if "reject" in status
                else "cancelled" if "cancel" in status else "waiting")
        counts[kind] += 1
        stamp, line = _trade_line(row)
        reason = _may(row, "status_message")
        line += f", {status}" + (f": {reason}" if reason and kind == "rejected" else "")
        found.append(({"rejected": 0, "waiting": 1}.get(kind, 2), stamp, line))
    if not found:
        return _result(f"{broker}: आज कोई ऑर्डर नहीं।" if hindi else f"{broker}: no orders today.", [])
    found.sort(key=lambda item: item[1], reverse=True)
    found.sort(key=lambda item: item[0])
    words = ({"done": "पूरे", "waiting": "बाकी", "rejected": "रिजेक्ट", "cancelled": "कैंसल"} if hindi
             else {kind: kind for kind in counts})
    parts = ", ".join(f"{number} {words[kind]}" for kind, number in counts.items() if number)
    total = (f"{broker}: आज {_hindi_count(len(found), 'ऑर्डर', read)}: {parts}।" if hindi
             else f"{broker}: {_count(len(found), 'order', 'orders', read)} today: {parts}.")
    return _result(total, [line for _, _, line in found])


def _trades(broker, read, hindi):
    found = sorted((_trade_line(row) for row in _rows(broker, "trades", read)), reverse=True)
    if not found:
        return _result(f"{broker}: आज कोई ट्रेड नहीं।" if hindi else f"{broker}: no trades today.", [])
    total = (f"{broker}: आज {_hindi_count(len(found), 'ट्रेड', read)}।" if hindi
             else f"{broker}: {_count(len(found), 'trade', 'trades', read)} today.")
    return _result(total, [line for _, line in found])


def _mf_holdings(broker, read, hindi):
    funds = []
    for row in _rows(broker, "mf_holdings", read):
        units = _number(row, "quantity")
        funds.append((units * _number(row, "last_price"), _text(row, "fund"), units, _number(row, "pnl")))
    if not funds:
        return _result(f"{broker}: कोई म्यूचुअल फंड नहीं।" if hindi else f"{broker}: no mutual funds.", [])
    funds.sort(key=lambda item: item[0], reverse=True)
    value, gain = sum(item[0] for item in funds), _gain(sum(item[3] for item in funds), hindi)
    total = (f"{broker} म्यूचुअल फंड: कीमत {_money(value)}, {gain}।" if hindi
             else f"{broker} mutual funds: value {_money(value)}, {gain}.")
    return _result(total, [f"{name}: {_plain(units)} units, {_money(worth)}, {_gain(pnl, hindi)}"
                           for worth, name, units, pnl in funds])


def _mf_orders(broker, read, hindi):
    found = [(_may(row, "order_timestamp"), f"{_text(row, 'fund')}: {_money(_number(row, 'amount'))}, "
              f"{_text(row, 'status')}, {_may(row, 'order_timestamp')[:10]}".rstrip(", "))
             for row in _rows(broker, "mf_orders", read)]
    if not found:
        return _result(f"{broker}: कोई म्यूचुअल फंड ऑर्डर नहीं।" if hindi else f"{broker}: no mutual fund orders.", [])
    found.sort(reverse=True)
    total = (f"{broker}: {_hindi_count(len(found), 'म्यूचुअल फंड ऑर्डर', read)}।" if hindi
             else f"{broker}: {_count(len(found), 'mutual fund order', 'mutual fund orders', read)}.")
    return _result(total, [line for _, line in found])


def _sips(broker, read, hindi):
    found, active = [], 0
    for row in _rows(broker, "sips", read):
        status = _text(row, "status")
        running = status.upper() == "ACTIVE"
        active += running
        due = _may(row, "next_instalment")[:10] if running else ""
        line = f"{_text(row, 'fund')}: {_money(_number(row, 'instalment_amount'))}, {status}"
        found.append(((not running, due or "9999"), line + (f", next {due}" if due else "")))
    if not found:
        return _result(f"{broker}: कोई SIP नहीं।" if hindi else f"{broker}: no SIPs.", [])
    found.sort()
    total = (f"{broker}: {_hindi_count(len(found), 'SIP', read)}, {active} चालू।" if hindi
             else f"{broker}: {_count(len(found), 'SIP', 'SIPs', read)}, {active} active.")
    return _result(total, [line for _, line in found])


def _band(row):
    return f"{_money(_number(row, 'minimum_price'))} to {_money(_number(row, 'maximum_price'))}"


def _ipos(broker, read, hindi, status):
    rows = _rows(broker, "ipos", read)
    if not rows:
        kind = ("आने वाला" if status == "upcoming" else "खुला") if hindi else status
        return _result(f"{broker}: कोई {kind} IPO नहीं।" if hindi else f"{broker}: no {kind} IPOs.", [])
    word = "आने वाले" if status == "upcoming" else "खुले"
    total = (f"{broker}: {_hindi_count(len(rows), 'IPO ' + word, read)}।" if hindi
             else f"{broker}: {_count(len(rows), 'IPO', 'IPOs', read)} {status}.")
    lines = []
    for row in rows:
        closes = _may(row, "bidding_end_date")
        lines.append(f"{_text(row, 'name')}: {_band(row)}" + (f", closes {closes}" if closes else ""))
    return _result(total, lines)


def _ipo(broker, read, hindi):
    row = _data(broker, read.pages[0])
    timeline = row.get("timeline") if isinstance(row, dict) else None
    parts = [_band(row), f"lot {_plain(_number(row, 'lot_size'))}"]
    for word, value in (("closes", _may(row, "bidding_end_date")), ("allotment", _may(timeline, "allotment_date")),
                        ("listing", _may(timeline, "listing_date"))):
        if value:
            parts.append(f"{word} {value}")
    return Answer(f"{_text(row, 'name')}: {', '.join(parts)}{'।' if hindi else '.'}", [], [])


def _ipo_applications(broker, read, hindi):
    lines = []
    for row in _rows(broker, "ipo_applications", read):
        bids = row.get("bids")
        bid = ""
        if isinstance(bids, list) and bids:
            bid = f"bid {_plain(_number(bids[0], 'quantity'))} at {_money(_number(bids[0], 'price'))}, "
        lines.append(f"{_text(row, 'symbol')}: {bid}{_text(row, 'status')}, "
                     f"{_plain(_number(row, 'units_allotted'))} allotted")
    if not lines:
        return _result(f"{broker}: कोई IPO अर्ज़ी नहीं।" if hindi else f"{broker}: no IPO applications.", [])
    total = (f"{broker}: {_hindi_count(len(lines), 'IPO अर्ज़ी', read)}।" if hindi
             else f"{broker}: {_count(len(lines), 'IPO application', 'IPO applications', read)}.")
    return _result(total, lines)


def _gtt(broker, read, hindi):
    found, active, triggered = [], 0, 0
    for row in _rows(broker, "gtt", read):
        status = _text(row, "status").lower()
        active += status == "active"
        triggered += status == "triggered"
        condition = _field(row, "condition")
        values = _field(condition, "trigger_values")
        if not isinstance(values, list) or not values:
            raise Unreadable("trigger_values")
        prices = " and ".join(_money(_number({"v": value}, "v")) for value in values)
        orders = [o for o in row.get("orders") or [] if isinstance(o, dict)]
        line = f"{_text(condition, 'tradingsymbol')}: trigger {prices}"
        if orders:
            line += f", quantity {_plain(_number(orders[0], 'quantity'))}"
        line += f", {status}"
        done = [_may(o, "status").lower() for o in orders if _may(o, "status")]
        if done:
            line += f", order {done[0]}"
        found.append((status != "active", line))
    if not found:
        return _result(f"{broker}: कोई GTT ट्रिगर नहीं।" if hindi else f"{broker}: no GTT triggers.", [])
    found.sort(key=lambda item: item[0])
    if hindi:
        total = f"{broker}: {_hindi_count(active, 'GTT ट्रिगर चालू', read)}"
        total += (f", {triggered} ट्रिगर हुए" if triggered else "") + "।"
    else:
        total = f"{broker}: {_count(active, 'active GTT trigger', 'active GTT triggers', read)}"
        total += (f", {triggered} triggered" if triggered else "") + "."
    return _result(total, [line for _, line in found])


_OPERATORS = {">=": "at or above", "<=": "at or below", ">": "above", "<": "below", "==": "at"}


def _alerts(broker, read, hindi):
    found, active = [], 0
    for row in _rows(broker, "alerts", read):
        status = _text(row, "status").lower()
        active += status == "enabled"
        operator = _OPERATORS.get(_text(row, "operator"))
        if operator is None:
            raise Unreadable("operator")
        target = (_may(row, "rhs_tradingsymbol") if _may(row, "rhs_type") == "instrument"
                  else _money(_number(row, "rhs_constant")))
        found.append((status != "enabled", f"{_text(row, 'lhs_tradingsymbol')} {operator} {target}, {status}"))
    if not found:
        return _result(f"{broker}: कोई अलर्ट नहीं।" if hindi else f"{broker}: no alerts.", [])
    found.sort(key=lambda item: item[0])
    total = (f"{broker}: {_hindi_count(active, 'अलर्ट चालू', read)}।" if hindi
             else f"{broker}: {_count(active, 'active alert', 'active alerts', read)}.")
    return _result(total, [line for _, line in found])


def _profile(broker, read, hindi):
    row = _data(broker, read.pages[0])
    name, exchanges = _text(row, "user_name"), _field(row, "exchanges")
    if not isinstance(exchanges, list):
        raise Unreadable("exchanges")
    listed = ", ".join(str(item) for item in exchanges)
    total = (f"{broker} प्रोफ़ाइल: {name}। एक्सचेंज: {listed}।" if hindi
             else f"{broker} profile: {name}. Exchanges: {listed}.")
    return Answer(total, [], [])


_TOPICS = {"funds": _funds, "positions": _positions, "mtf": _positions, "orders": _orders, "trades": _trades,
           "mf_holdings": _mf_holdings, "mf_orders": _mf_orders, "sips": _sips, "ipo": _ipo,
           "ipo_applications": _ipo_applications, "gtt": _gtt, "alerts": _alerts, "profile": _profile}


def answer(broker_name, topic, read, hindi, status="open"):
    """An Answer for one broker's read of `topic`. status: which IPO list was asked. Raises Unreadable."""
    if not read.pages:
        raise Unreadable("no page")
    if topic == "ipos":
        return _ipos(broker_name, read, hindi, status)
    return _TOPICS[topic](broker_name, read, hindi)
