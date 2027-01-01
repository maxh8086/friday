"""Price alert rules: which levels are watched, when a level is crossed, when a check is due, and the wording.

Pure code, no model and no network. A drop watch is a level below its reference price; a sell target is a level
set by the user. A level fires once per side: it re-arms only after a fresh quote is back on the other side.
A stale, closed (unless allowed) or missing quote never fires and never changes the state.
"""

import dataclasses
import re
from datetime import datetime, time, timedelta

import news_escalate
import quotes

CHECK_SECONDS = 300
ASK = ("I have a private notification about the portfolio. Shall I tell you?",
       "पोर्टफोलियो के बारे में मेरी एक निजी सूचना है। क्या मैं आपको बताऊँ?")
ASK_HINDI = "क्या मैं आपको बताऊँ?"     # added after the English question when the listen language is en+hi
UNAVAILABLE = ("Price watching is unavailable right now.", "अभी कीमत की निगरानी उपलब्ध नहीं है।")
NOTHING_WAITING = ("No price alerts are waiting.", "कोई प्राइस अलर्ट बाकी नहीं है।")
FULL_TIME = time(15, 30)     # the full text of a short-form alert comes after this, IST, on a trading day
YES_WORDS = {"yes", "y", "yeah", "yep", "ok", "okay", "yes please", "tell me", "yes tell me", "batao", "bata do",
             "haan", "han", "ha", "ji", "हाँ", "हां", "हा", "हाँ बताओ", "हां बताओ", "बताओ"}
NO_WORDS = {"no", "n", "nope", "nahi", "nahin", "na", "not now", "नहीं", "नही", "रहने दो", "बाद में"}
SHORT_WORDS = {"short", "short batao", "short mein batao", "short me batao", "short में बताओ", "short में", "short me",
               "छोटा बताओ", "छोटे में बताओ"}
SILENT_WORDS = {"silent", "silently", "chup", "chup raho", "text only", "text mein", "चुप", "चुप रहो",
                "बिना आवाज़", "बिना आवाज"}
COMMAND_WORDS = {"price alerts", "price alert", "alerts", "alerts batao", "price alerts batao", "alerts bata do",
                 "price alerts bata do", "price alerts बताओ", "alerts बताओ", "अलर्ट बताओ", "price alerts दिखाओ",
                 "अलर्ट दिखाओ", "portfolio news", "company news", "company news batao"}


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
    """The full wording for crossed levels, closing prices and company news. Only call this after a yes, with private
    items unlocked. A news line is the line itself; an unclear filing that could not be read says so."""
    lines = []
    for item in items:
        if item["kind"] == "news":
            scan = item.get("unclear") and not item.get("filing")
            lines.append(item["line"] + (f" {news_escalate.SCAN_LINE}" if scan else ""))
        elif item["kind"] == "news_summary":
            lines.append(item["line"])
        elif item["kind"] == "close":
            lines.append(f"{item['name']}: बंद होने पर कीमत {item['price']:.2f} है।" if hindi
                         else f"{item['name']}: closing price {item['price']:.2f}.")
        elif hindi:
            side = "नीचे" if item["kind"] == "drop" else "ऊपर"
            lines.append(f"{item['name']}: कीमत {item['price']:.2f} है, जो आपके {item['level']:.2f} स्तर पर या उससे {side} है।")
        else:
            side = "below" if item["kind"] == "drop" else "above"
            lines.append(f"{item['name']}: price {item['price']:.2f} is at or {side} your "
                         f"{'drop' if item['kind'] == 'drop' else 'sell'} level of {item['level']:.2f}.")
    return " ".join(lines)


def short_text(items, hindi):
    """Name and one line only, no price."""
    return " ".join(_short_one(item, hindi) for item in items)


def _short_one(item, hindi):
    if item["kind"] == "news":
        return f"{item['name']} की कंपनी खबर है।" if hindi else f"{item['name']} has company news."
    if item["kind"] == "news_summary":
        return "आपकी कंपनी खबरों का सारांश तैयार है।" if hindi else "Your company news summary is ready."
    if hindi:
        return f"{item['name']} की आज की अपडेट है।" if item["kind"] == "close" \
            else f"{item['name']} आपके स्तर तक पहुँच गई है।"
    return f"{item['name']} has today's closing update." if item["kind"] == "close" \
        else f"{item['name']} has reached one of your price levels."


def links(items):
    """The links to show (never speak) with the items told: a news line's filing, or a summary's links. No duplicates."""
    found = []
    for item in items:
        if item["kind"] == "news" and item.get("link"):
            found.append(item["link"])
        elif item["kind"] == "news_summary":
            found += list(item.get("links") or [])
    return list(dict.fromkeys(found))


# ---- what waits, and the answers to the question (Task 5) -----------------------------------------------------------
# A waiting item is an alert dict plus two fields: asked (its question was opened) and full_after (ISO time, or "" when
# the full text is due now). A short answer sets full_after to the next close; a no leaves the item waiting, not asked.

def question_line(language):
    """The question Friday asks: the English sentence, then the Hindi question when the listen language is en+hi."""
    return f"{ASK[0]} {ASK_HINDI}" if language == "en+hi" else ASK[0]


def now():
    """The clock the watcher reads. Tests replace it."""
    return datetime.now(quotes.IST)


def _words(text):
    return " ".join(re.sub(r"[^\w\u0900-\u097f\s]", "", str(text or "").lower()).split())


def answer_word(text):
    """"yes", "no", "short" or "silent" when the whole reply is one of those words (English or Hindi), else None."""
    words = _words(text)
    for word, forms in (("yes", YES_WORDS), ("no", NO_WORDS), ("short", SHORT_WORDS), ("silent", SILENT_WORDS)):
        if words in forms:
            return word
    return None


def command(text):
    """True when the whole sentence asks what price alerts are waiting ("price alerts", "alerts batao")."""
    return _words(text) in COMMAND_WORDS


def add_waiting(waiting, items):
    """The waiting items with the new ones added, each not yet asked."""
    return [dict(w) for w in waiting] + [dict(item, asked=False, full_after="") for item in items]


def _due(waiting_item, moment):
    if waiting_item.get("full_after"):
        return datetime.fromisoformat(waiting_item["full_after"]) <= moment
    return not waiting_item.get("asked", False)


def _pending(waiting_item):
    """Asked, and waiting for a yes, no or short answer; the full text is not due yet."""
    return bool(waiting_item.get("asked")) and not waiting_item.get("full_after")


def question_due(waiting, moment):
    """True when a question should be opened now: a new item, or a short item whose full text is due."""
    return any(_due(w, moment) for w in waiting)


def mark_asked(waiting, moment):
    """Marks the items due for a question as asked (their full text is due now, so the full_after time is cleared)."""
    out = []
    for w in waiting:
        w = dict(w)
        if _due(w, moment):
            w["asked"], w["full_after"] = True, ""
        out.append(w)
    return out


def pending(waiting):
    """The waiting items a yes would tell."""
    return [dict(w) for w in waiting if _pending(w)]


def next_full(moment):
    """When the full text of a short alert is due: 15:30 IST today if it is a weekday before the close, else 15:30 on the
    next weekday."""
    local = quotes._ist(moment)
    day = local.date()
    if local.weekday() >= 5 or local.hour * 60 + local.minute >= quotes.CLOSE_MINUTE:
        day += timedelta(days=1)
        while day.weekday() >= 5:
            day += timedelta(days=1)
    return datetime.combine(day, FULL_TIME, tzinfo=quotes.IST).isoformat()


def deliver(waiting, moment, mode):
    """What a yes, short or silent answer tells, and the waiting list after it. mode "short" keeps the items until their
    full text is due; "full" removes them. Items not yet asked are never told."""
    told = pending(waiting)
    if mode == "short":
        due_at = next_full(moment)
        left = [dict(w, full_after=due_at) if _pending(w) else dict(w) for w in waiting]
    else:
        left = [dict(w) for w in waiting if not _pending(w)]
    return told, left


def closing_items(table, symbols):
    """One closing item for each watched company whose sheet quote is usable (fresh or closed) after the close."""
    found = []
    for symbol in symbols:
        quote = table.get(symbol)
        if quote is None or quote.price is None or quote.status not in ("fresh", "closed"):
            continue
        found.append({"kind": "close", "symbol": symbol, "name": quote.name, "price": quote.price, "level": None,
                      "time": quote.time.isoformat() if quote.time else ""})
    return found
