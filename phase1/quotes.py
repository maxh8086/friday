"""Prices from Friday's quote sheet, with their status. The sheet holds symbols and GOOGLEFINANCE formulas only.

Times are India time (UTC+05:30). A quote older than 30 minutes in market hours is stale; outside them it is closed.
"""

import math
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import google_auth

IST = timezone(timedelta(hours=5, minutes=30))
NIFTY = "INDEXNSE:NIFTY_50"
SENSEX = "INDEXBOM:SENSEX"
STALE_AFTER = timedelta(minutes=30)
OPEN_MINUTE = 9 * 60 + 15
CLOSE_MINUTE = 15 * 60 + 30
HOLIDAY_CHECK_MINUTE = 9 * 60 + 45
SHEET_EPOCH = datetime(1899, 12, 30, tzinfo=IST)

# The symbols last written to each sheet, so an unchanged list is not written again.
_written = {}
# One reader or writer at a time: the watcher and a price question share the sheet, so a write and its read stay paired.
_sheet_lock = threading.Lock()


@dataclass(frozen=True)
class Quote:
    symbol: str
    price: float | None
    change_pct: float | None
    name: str
    time: datetime | None
    status: str   # fresh, closed, stale or unavailable


def _ist(moment):
    if moment is None:
        return None
    if moment.tzinfo is None:
        return moment.replace(tzinfo=IST)
    return moment.astimezone(IST)


def from_serial(value):
    """A Sheets date serial (days since 1899-12-30, India time) as a datetime."""
    return SHEET_EPOCH + timedelta(days=value)


def market_open(now, nifty_time):
    """Mon to Fri 09:15 to 15:30 IST. A weekday NIFTY quote from an earlier day, read at 09:45 or later, means a holiday.
    With no NIFTY time the weekday hours alone decide, so a failed read never turns quotes into closed."""
    local = _ist(now)
    if local.weekday() >= 5:
        return False
    minute = local.hour * 60 + local.minute
    if not OPEN_MINUTE <= minute <= CLOSE_MINUTE:
        return False
    last = _ist(nifty_time)
    if last is not None and last.date() < local.date() and minute >= HOLIDAY_CHECK_MINUTE:
        return False
    return True


def status_for(time, now, market_open):
    """fresh, stale (market open and the quote older than 30 minutes), closed, or unavailable (no time)."""
    quoted = _ist(time)
    if quoted is None:
        return "unavailable"
    if not market_open:
        return "closed"
    return "stale" if _ist(now) - quoted > STALE_AFTER else "fresh"


def _number(cell):
    if isinstance(cell, bool) or not isinstance(cell, (int, float)) or not math.isfinite(cell):
        return None
    return float(cell)


def _text(cell):
    return cell if isinstance(cell, str) else ""


def _time(cell):
    value = _number(cell)
    return None if value is None else from_serial(value)


def _parse(symbol, row):
    cells = list(row) + [None] * (5 - len(row))
    price = _number(cells[1])
    quoted = _time(cells[4])
    return {"symbol": symbol, "price": price, "change_pct": _number(cells[2]),
            "name": _text(cells[3]), "time": quoted if price is not None else None}


def get(symbols, sheet_id, now=None):
    """Quotes for the symbols, keyed by symbol, plus NIFTY (its trade time decides whether the market is open).
    Writes the symbol list only when it differs from the last write to this sheet, then reads it back once.
    Sheet errors (google_auth.GoogleError) propagate."""
    now = _ist(now) if now is not None else datetime.now(IST)
    wanted = []
    for symbol in list(symbols) + [NIFTY]:
        if symbol not in wanted:
            wanted.append(symbol)
    with _sheet_lock:
        if _written.get(sheet_id) != tuple(wanted):
            google_auth.sheet_write(sheet_id, [[symbol] for symbol in wanted])
            _written[sheet_id] = tuple(wanted)
        rows = google_auth.sheet_read(sheet_id, len(wanted))
    rows = list(rows) + [[]] * (len(wanted) - len(rows))
    # a row belongs to a symbol only when its first cell is that symbol; any other row is no quote at all
    owned = [list(row) if list(row)[:1] == [symbol] else [] for symbol, row in zip(wanted, rows)]
    parsed = {symbol: _parse(symbol, row) for symbol, row in zip(wanted, owned)}
    is_open = market_open(now, parsed[NIFTY]["time"])
    result = {}
    for symbol, item in parsed.items():
        status = "unavailable" if item["price"] is None else status_for(item["time"], now, is_open)
        result[symbol] = Quote(symbol, item["price"], item["change_pct"], item["name"], item["time"], status)
    return result
