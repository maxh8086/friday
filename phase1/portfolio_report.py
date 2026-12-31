"""Holdings and levels: the arithmetic and every sentence about them. The local model is not used here.

- position() says where a price stands against one level: above, near or below, and the signed percent from it.
- summary() adds up the holdings that have a usable quote. A company without one is named and left out of the total;
  it is never counted as 0. Gain covers only the companies with a buy price.
- summary_text() and level_text() are spoken aloud, so they are short plain facts. They never recommend anything.
"""

from dataclasses import dataclass
from decimal import Decimal

NEAR_PERCENT = 2.0
USABLE = ("fresh", "closed")
HINDI_STATE = {"above": "ऊपर है", "near": "के पास है", "below": "नीचे है"}
HINDI_LEVEL = {"sell": "बेचने का स्तर", "buy": "खरीद का स्तर"}


@dataclass(frozen=True)
class Summary:
    value: float
    day_change: float | None      # None when a usable holding has no change percent
    gain: float | None            # None when no usable holding has a buy price
    priced: int                   # companies with a usable quote
    with_cost: int                # priced companies that also have a buy price
    total: int                    # companies held
    unavailable: list
    accounts: list                # each account covered: a broker's name, or the last four digits of a typed account
    time: str                     # oldest quote time used, HH:MM ("" when none)
    sources: tuple = ()           # (broker name, sync time) for each synced account covered
    typed: bool = False           # some holding was typed by the user


def indian(value: float) -> str:
    """2850.4 as 2,850.40 and 1234567.5 as 12,34,567.50."""
    whole, fraction = f"{abs(value):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{'-' if value < 0 else ''}{whole}.{fraction}"


def _usable(quote):
    return quote is not None and quote.status in USABLE and quote.price is not None


def _clock(moment):
    return moment.strftime("%H:%M") if moment else ""


def _base(symbol):
    """The short name shown for a symbol with no company name: the NSE symbol, or for BSE (a numeric code) a plain
    phrase, so no code is ever spoken or shown."""
    if symbol.startswith("BOM:"):
        return "BSE-listed company"
    return symbol.split(":", 1)[-1]


def _join(items, hindi):
    if len(items) <= 1:
        return "".join(items)
    return (" और " if hindi else " and ").join([", ".join(items[:-1]), items[-1]])


def position(price: float, level: float, kind: str) -> tuple[str, float]:
    """The state of a price against a level, and the signed percent from the level. For a sell level, a price at or
    above it is above; below it, within NEAR_PERCENT is near. For a buy level, within NEAR_PERCENT either side is
    near."""
    percent = (price - level) / level * 100
    if kind == "sell":
        if price >= level:
            return "above", percent
        return ("near" if percent >= -NEAR_PERCENT else "below"), percent
    if abs(percent) <= NEAR_PERCENT:
        return "near", percent
    return ("above" if percent > 0 else "below"), percent


def _by_company(holdings):
    """One entry per symbol: company name, total quantity, accounts (in the order they first appear)."""
    companies = {}
    for held in holdings:
        entry = companies.setdefault(held.symbol, {"company": held.company, "quantity": Decimal(0), "accounts": []})
        entry["quantity"] += held.quantity
        if held.account not in entry["accounts"]:
            entry["accounts"].append(held.account)
    return companies


def summary(holdings, quotes, levels, synced=None) -> Summary:
    """`synced` maps a broker account name to its sync time ("YYYY-MM-DD HH:MM"), for the source line."""
    value = 0.0
    day_change = 0.0
    day_known = True
    gain = 0.0
    priced = 0
    with_cost = 0
    unavailable = []
    times = []
    accounts = set()
    companies = _by_company(holdings)
    for symbol, entry in companies.items():
        accounts.update(entry["accounts"])
        quote = quotes.get(symbol)
        if not _usable(quote):
            unavailable.append(entry["company"] or _base(symbol))
            continue
        quantity = float(entry["quantity"])
        priced += 1
        value += quantity * quote.price
        if quote.time is not None:
            times.append(quote.time)
        if quote.change_pct is None:
            day_known = False
        else:
            day_change += quantity * quote.price * quote.change_pct / (100 + quote.change_pct)
        level = levels.get(symbol) if levels else None
        if level is not None and level.buy is not None:
            with_cost += 1
            gain += quantity * (quote.price - level.buy)
    synced = synced or {}
    covered = sorted(accounts)
    sources = tuple((account, synced.get(account, "")) for account in covered if not account.isdigit()
                    and account in synced)
    return Summary(
        value=value,
        day_change=day_change if day_known else None,
        gain=gain if with_cost else None,
        priced=priced,
        with_cost=with_cost,
        total=len(companies),
        unavailable=unavailable,
        accounts=covered,
        time=_clock(min(times)) if times else "",
        sources=sources,
        typed=any(account.isdigit() for account in covered),
    )


def summary_text(s: Summary, hindi: bool) -> str:
    names = _join(s.unavailable, hindi)
    lines = []
    labels = [f"{name} as of {when}" if when else name for name, when in s.sources]
    if s.typed:
        labels.append("आपका टाइप किया हुआ" if hindi else "typed by you")
    if labels:
        lines.append(("स्रोत: " + _join(labels, hindi) + "।") if hindi else f"Source: {_join(labels, hindi)}.")
    if s.priced == 0:
        if hindi:
            lines.append(f"कुल मूल्य उपलब्ध नहीं है, {s.total} कंपनियों में से किसी की कीमत नहीं मिली।")
        else:
            lines.append(f"The total is unavailable: no price is available for any of the {s.total} companies.")
    else:
        if hindi:
            time = f", समय {s.time}" if s.time else ""
            lines.append(f"कुल मूल्य ₹{indian(s.value)}{time}।")
        else:
            time = f", as of {s.time}" if s.time else ""
            lines.append(f"Total value ₹{indian(s.value)}{time}.")
        if s.day_change is not None:
            up = s.day_change >= 0
            amount = indian(abs(s.day_change))
            if hindi:
                lines.append(f"आज {'ऊपर' if up else 'नीचे'} ₹{amount}।")
            else:
                lines.append(f"{'Up' if up else 'Down'} ₹{amount} today.")
        if s.gain is not None:
            up = s.gain >= 0
            amount = indian(abs(s.gain))
            partial = s.with_cost < s.priced
            if hindi:
                count = f", {s.priced} में से {s.with_cost} कंपनियों का खरीद मूल्य है" if partial else ""
                lines.append(f"{'लाभ' if up else 'घाटा'} ₹{amount}{count}।")
            else:
                count = f" on {s.with_cost} of {s.priced} companies" if partial else ""
                lines.append(f"{'Gain' if up else 'Loss'} ₹{amount}{count}.")
    if s.unavailable:
        if hindi:
            lines.append(f"उपलब्ध नहीं: {names}। इन्हें कुल में नहीं जोड़ा गया है।")
        else:
            lines.append(f"Unavailable: {names}. They are left out of the total.")
    return " ".join(lines)


def level_text(label: str, quote, levels, quantity: Decimal, hindi: bool) -> str:
    if not _usable(quote):
        if hindi:
            return f"{label} की कीमत उपलब्ध नहीं है, इसलिए स्तर की जाँच नहीं हो सकती।"
        return f"{label}: price unavailable, so the levels can't be checked."
    clock = _clock(quote.time)
    if hindi:
        time = f", समय {clock}" if clock else ""
        lines = [f"{label} कीमत ₹{indian(quote.price)}{time}।"]
    else:
        time = f", as of {clock}" if clock else ""
        lines = [f"{label} price ₹{indian(quote.price)}{time}."]
    if levels is None or (levels.buy is None and levels.sell is None):
        lines.append(f"{label} के लिए कोई स्तर सेट नहीं है।" if hindi else f"No levels set for {label}.")
    for kind, level in (("sell", levels.sell if levels else None), ("buy", levels.buy if levels else None)):
        if level is None:
            continue
        state, percent = position(quote.price, level, kind)
        if hindi:
            lines.append(f"{HINDI_LEVEL[kind]} ₹{indian(level)} है, कीमत {HINDI_STATE[state]} ({percent:+.2f}%)।")
        else:
            lines.append(f"Your {kind} price is ₹{indian(level)}. The price is {state} it ({percent:+.2f}%).")
    if quantity > 0:
        count = f"{quantity:f}"
        lines.append(f"आपके पास {count} शेयर हैं।" if hindi else f"You have {count} shares.")
    return " ".join(lines)


def summary_table(holdings, quotes, levels) -> str:
    rows = ["Company | Quantity | Price | Value | Day change | Buy price"]
    for symbol, entry in _by_company(holdings).items():
        quote = quotes.get(symbol)
        name = entry["company"] or _base(symbol)
        quantity = f"{entry['quantity']:f}"
        level = levels.get(symbol) if levels else None
        buy = indian(level.buy) if level is not None and level.buy is not None else "-"
        if not _usable(quote):
            rows.append(f"{name} | {quantity} | unavailable | unavailable | - | {buy}")
            continue
        value = float(entry["quantity"]) * quote.price
        change = "-"
        if quote.change_pct is not None:
            change = indian(value * quote.change_pct / (100 + quote.change_pct))
        rows.append(f"{name} | {quantity} | {indian(quote.price)} | {indian(value)} | {change} | {buy}")
    return "\n".join(rows)
