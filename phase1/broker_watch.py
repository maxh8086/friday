"""
When a Zerodha trigger executes (plan item P.6). Pure: due() says when to read, news() what has not been told yet.
What was told is kept by the caller, in memory only.
"""

from datetime import datetime

EVERY_SECONDS = 300
OPEN, CLOSE = "09:15", "15:35"        # market closes at 15:30; 5 extra minutes allow one closing pass


def due(now: datetime, last, mono: float) -> bool:
    """Weekdays, market hours (plus one closing pass after 15:30), at most every five minutes. `last` is the
    monotonic time of the last read, or None."""
    if now.weekday() >= 5 or not OPEN <= now.strftime("%H:%M") <= CLOSE:
        return False
    return last is None or mono - last >= EVERY_SECONDS


def _rows(read, key):
    for page in read.pages:
        found = page.get(key) if isinstance(page, dict) else None
        for row in found if isinstance(found, list) else []:
            if isinstance(row, dict):
                yield row


def _text(row, key):
    value = row.get(key) if isinstance(row, dict) else None
    return " ".join(value.split()) if isinstance(value, str) else ""


def _today(row, today):
    return _text(row, "updated_at")[:10] == today


def news(gtts, alerts, told: set, today: str, hindi: bool) -> list:
    """The lines not told yet: a GTT triggered today, then its order completing or being rejected; an alert triggered
    today. Adds what it returns to `told`. An item missing what a line needs is left out."""
    lines = []
    for row in _rows(gtts, "data"):
        symbol = _text(row.get("condition"), "tradingsymbol")
        if _text(row, "status").lower() != "triggered" or not _today(row, today) or not symbol or "id" not in row:
            continue
        if ("gtt", row["id"]) not in told:
            told.add(("gtt", row["id"]))
            lines.append(f"Zerodha: {symbol} का GTT ट्रिगर हुआ।" if hindi else f"Zerodha: the GTT on {symbol} triggered.")
        for order in row.get("orders") or []:
            status = _text(order, "status").lower()
            if status not in ("complete", "rejected") or ("order", row["id"], status) in told:
                continue
            told.add(("order", row["id"], status))
            if status == "complete":
                lines.append(f"Zerodha: {symbol} का GTT ऑर्डर पूरा हुआ।" if hindi
                             else f"Zerodha: the GTT order for {symbol} completed.")
            else:
                reason = _text(order, "status_message")
                tail = f": {reason}" if reason else ""
                lines.append(f"Zerodha: {symbol} का GTT ऑर्डर रिजेक्ट हुआ{tail}।" if hindi
                             else f"Zerodha: the GTT order for {symbol} was rejected{tail}.")
    for row in _rows(alerts, "alerts"):
        count, symbol = row.get("alert_count"), _text(row, "lhs_tradingsymbol")
        if not isinstance(count, int) or count <= 0 or not symbol or not _today(row, today):
            continue
        key = ("alert", _text(row, "uuid") or symbol, count)
        if key not in told:
            told.add(key)
            lines.append(f"Zerodha: {symbol} का अलर्ट ट्रिगर हुआ।" if hindi
                         else f"Zerodha: the alert on {symbol} triggered.")
    return lines
