"""Price alert rules: which levels are watched, when a level is crossed, when a check is due, and the wording.

Pure code, no model and no network. A drop watch is a level below its reference price; a sell target is a level
set by the user. A level fires once per side: it re-arms only after a fresh quote is back on the other side.
A stale, closed (unless allowed) or missing quote never fires and never changes the state.
"""

import dataclasses

import quotes

CHECK_SECONDS = 300
ASK = ("I have a private notification about the portfolio. Shall I tell you?",
       "पोर्टफोलियो के बारे में मेरी एक निजी सूचना है। क्या मैं आपको बताऊँ?")
UNAVAILABLE = ("Price watching is unavailable right now.", "अभी कीमत की निगरानी उपलब्ध नहीं है।")


@dataclasses.dataclass(frozen=True)
class Target:
    key: str       # symbol|kind|level: a changed level is a new key, so it is armed
    symbol: str
    kind: str      # "drop" or "sell"
    level: float


def _key(symbol, kind, level):
    return f"{symbol}|{kind}|{level:.4f}"


def targets(watches, levels):
    """Every level to watch: a drop watch's level is reference * (1 - drop_percent / 100), and each sell level."""
    found = []
    for symbol, watch in watches.items():
        level = watch.reference * (1 - watch.drop_percent / 100)
        found.append(Target(_key(symbol, "drop", level), symbol, "drop", level))
    for symbol, fields in levels.items():
        if fields.sell is not None:
            found.append(Target(_key(symbol, "sell", fields.sell), symbol, "sell", fields.sell))
    return found


def _usable(quote, allow_closed):
    return quote.price is not None and (quote.status == "fresh" or (allow_closed and quote.status == "closed"))


def _crossed(target, price):
    return price <= target.level if target.kind == "drop" else price >= target.level


def evaluate(targets, quotes_by_symbol, fired, allow_closed):
    """The alerts that fire now, and the new set of fired keys. Keys of targets no longer watched are dropped."""
    current = {target.key for target in targets}
    new_fired = {key for key in fired if key in current}
    items = []
    for target in targets:
        quote = quotes_by_symbol.get(target.symbol)
        if quote is None or not _usable(quote, allow_closed):
            continue
        if _crossed(target, quote.price):
            if target.key not in new_fired:
                new_fired.add(target.key)
                items.append({"kind": target.kind, "symbol": target.symbol, "name": quote.name,
                              "price": quote.price, "level": target.level,
                              "time": quote.time.isoformat() if quote.time else ""})
        else:
            new_fired.discard(target.key)
    return items, new_fired


def due(now, last_check, nifty_time=None):
    """A check is due in market hours (see quotes.market_open) when none ran yet or 300 s have passed since the last."""
    if not quotes.market_open(now, nifty_time):
        return False
    if last_check is None:
        return True
    return (quotes._ist(now) - quotes._ist(last_check)).total_seconds() >= CHECK_SECONDS


def closing_due(now, closed_on, market_traded_today):
    """The closing line is due once, after 15:30 on a day the market traded. closed_on is the IST date it was last said."""
    local = quotes._ist(now)
    if local.weekday() >= 5 or not market_traded_today:
        return False
    if local.hour * 60 + local.minute <= quotes.CLOSE_MINUTE:
        return False
    return closed_on != local.date().isoformat()


def full_text(items, hindi):
    """The full wording for crossed levels. Only call this after a yes, with private items unlocked."""
    lines = []
    for item in items:
        if hindi:
            side = "नीचे" if item["kind"] == "drop" else "ऊपर"
            lines.append(f"{item['name']}: कीमत {item['price']:.2f} है, जो आपके {item['level']:.2f} स्तर पर या उससे {side} है।")
        else:
            side = "below" if item["kind"] == "drop" else "above"
            lines.append(f"{item['name']}: price {item['price']:.2f} is at or {side} your "
                         f"{'drop' if item['kind'] == 'drop' else 'sell'} level of {item['level']:.2f}.")
    return " ".join(lines)


def short_text(items, hindi):
    """Name and one line only, no price."""
    if hindi:
        return " ".join(f"{item['name']} आपके स्तर तक पहुँच गई है।" for item in items)
    return " ".join(f"{item['name']} has reached one of your price levels." for item in items)
