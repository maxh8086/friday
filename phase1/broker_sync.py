"""Broker holdings as proposed changes, and the sentence that reads them back. Pure: nothing is written here, nothing is
fetched. portfolio_store.apply_sync() writes a Sync after a yes.

- A row's quantity is the broker's quantity plus its unsettled shares (t1). Pledged and margin shares are said, not
  added. A discrepancy flag is said.
- A holding in the broker's account is replaced by the sync; a typed holding of the same share (a four-digit account)
  is only listed in same_as_typed, and is removed only after a yes.
- The buy level is the quantity-weighted average of the broker averages across synced accounts; a row with no average
  (0 or missing) gives no buy level, so the old one stays.
- A row with no usable symbol is listed in skipped and never saved.
"""

from dataclasses import dataclass
from decimal import Decimal

from instruments import Instrument


@dataclass(frozen=True)
class Proposed:
    item: Instrument
    quantity: Decimal          # the total: broker quantity plus unsettled shares
    t1: Decimal
    pledged: Decimal
    mtf: Decimal
    discrepancy: bool
    average: float | None


@dataclass(frozen=True)
class Sync:
    account: str               # the broker's name: "Upstox" or "Zerodha"
    entries: list              # Proposed, one per company the broker reports with a quantity
    added: list                # Proposed
    changed: list              # (Proposed, the quantity held before)
    gone: list                 # Holding: held in this account, not in the broker's list
    buys: list                 # (Instrument, buy level) for companies with a usable average
    same_as_typed: list        # (typed Holding, Proposed): listed only, removed only on a yes
    skipped: list              # company names (or a plain phrase) of rows with no usable symbol
    rows: int                  # how many rows the broker sent
    buy_changes: list          # (company name, existing buy price, new buy price) where an existing one would change


BROKER_NAMES = {"upstox": ("upstox", "अपस्टॉक्स", "अपस्टोक्स"), "zerodha": ("zerodha", "ज़ेरोधा", "जेरोधा")}


def sync_command(text: str) -> str | None:
    """The broker key ("upstox" or "zerodha") when the whole sentence asks for its sync, else None. Only these forms:
    "sync upstox", "upstox sync", with "karo" or "करो" after, and the Devanagari name or "सिंक" forms."""
    sentence = " ".join(text.strip().lower().rstrip(".!?।").split())
    for key, names in BROKER_NAMES.items():
        for name in names:
            for tail in ("", " karo", " करो"):
                forms = {f"sync {name}{tail}", f"{name} sync{tail}", f"{name} सिंक{tail}", f"सिंक {name}{tail}"}
                if sentence in forms:
                    return key
    return None


def _is_typed(account: str) -> bool:
    return account.isdigit()


def _same_company(holding, item: Instrument) -> bool:
    return (bool(item.isin) and holding.isin == item.isin) or holding.symbol == item.symbol


def propose(rows, holdings, levels, account: str, names: dict | None = None) -> Sync:
    """The changes a broker's rows would make to `account`. `holdings` is the store's list of Holding, `levels` the
    store's levels (not written here), `names` the quote sheet's company names by symbol."""
    names = names or {}
    merged = {}
    skipped = []
    for row in rows:
        total = row.quantity + row.t1
        if not row.symbol:
            if total > 0:
                skipped.append(row.company or "a holding with no usable symbol")
            continue
        if total <= 0:
            continue
        entry = merged.setdefault(row.symbol, {"isin": row.isin, "company": "", "quantity": Decimal(0), "t1": Decimal(0),
                                               "pledged": Decimal(0), "mtf": Decimal(0), "discrepancy": False,
                                               "cost": Decimal(0), "costed": Decimal(0)})
        entry["company"] = entry["company"] or row.company
        entry["isin"] = entry["isin"] or row.isin
        entry["quantity"] += total
        entry["t1"] += row.t1
        entry["pledged"] += row.pledged
        entry["mtf"] += row.mtf
        entry["discrepancy"] = entry["discrepancy"] or row.discrepancy
        if row.average is not None:
            entry["cost"] += total * row.average
            entry["costed"] += total

    entries = []
    for symbol, entry in merged.items():
        name = entry["company"] or names.get(symbol) or symbol.split(":", 1)[-1]
        average = float(entry["cost"] / entry["costed"]) if entry["costed"] else None
        entries.append(Proposed(item=Instrument(isin=entry["isin"], symbol=symbol, name=name),
                                quantity=entry["quantity"], t1=entry["t1"], pledged=entry["pledged"],
                                mtf=entry["mtf"], discrepancy=entry["discrepancy"], average=average))

    mine = {}
    for held in holdings:
        if held.account == account:
            mine[held.symbol] = mine.get(held.symbol, Decimal(0)) + held.quantity
    added = [p for p in entries if p.item.symbol not in mine]
    changed = [(p, mine[p.item.symbol]) for p in entries
               if p.item.symbol in mine and mine[p.item.symbol] != p.quantity]
    reported = {p.item.symbol for p in entries}
    gone = [h for h in holdings if h.account == account and h.symbol not in reported]

    buys = []
    for p in entries:
        if p.average is None:
            continue
        cost, quantity = p.average * float(p.quantity), float(p.quantity)
        for other in holdings:
            if other.account != account and not _is_typed(other.account) and other.symbol == p.item.symbol \
                    and other.average is not None:
                cost += other.average * float(other.quantity)
                quantity += float(other.quantity)
        buys.append((p.item, cost / quantity))

    same_as_typed = [(h, p) for p in entries for h in holdings
                     if _is_typed(h.account) and _same_company(h, p.item)]
    buy_changes = []
    for item, buy in buys:
        old = (levels or {}).get(item.symbol)
        if old is not None and old.buy is not None and old.buy != buy:
            buy_changes.append((item.name, old.buy, buy))
    return Sync(account=account, entries=entries, added=added, changed=changed, gone=gone, buys=buys,
                same_as_typed=same_as_typed, skipped=skipped, rows=len(rows), buy_changes=buy_changes)


def _names(items: list) -> str:
    return ", ".join(items)


def readback(sync: Sync, hindi: bool, drop_accounts=()) -> str:
    """The sentence read back before a yes: the account named whole, what is added, changed and gone, the buy prices
    that would change, the typed rows of drop_accounts that would be removed (with their account digits), what is said
    but not added, and what is not saved. Ends with the question that asks for a yes."""
    name = sync.account
    if sync.rows == 0:
        if sync.gone:
            count = len(sync.gone)
            if hindi:
                return f"{name} ने कोई होल्डिंग नहीं भेजी; {name} की {count} होल्डिंग हटाई जाएँगी। सेव करूँ?"
            return f"{name} returned no holdings: all {count} {name} holdings would be removed. Save?"
        return (f"{name} से कोई होल्डिंग नहीं मिली; कुछ बदलना नहीं है।" if hindi
                else f"{name} returned no holdings. Nothing to change.")
    parts = []
    if hindi:
        parts.append(f"{name}: {len(sync.entries)} होल्डिंग।")
        if sync.added:
            parts.append("नई: " + _names([p.item.name for p in sync.added]) + "।")
        if sync.changed:
            parts.append("बदली: " + "; ".join(f"{p.item.name} {old:f} से {p.quantity:f}" for p, old in sync.changed) + "।")
        if sync.gone:
            parts.append("हटेगी: " + _names([h.company or h.symbol for h in sync.gone]) + "।")
    else:
        parts.append(f"{name}: {len(sync.entries)} holdings.")
        if sync.added:
            parts.append("Added: " + _names([p.item.name for p in sync.added]) + ".")
        if sync.changed:
            parts.append("Changed: " + "; ".join(f"{p.item.name} {old:f} to {p.quantity:f}"
                                                 for p, old in sync.changed) + ".")
        if sync.gone:
            parts.append("Gone: " + _names([h.company or h.symbol for h in sync.gone]) + ".")
    for name_, old, new in sync.buy_changes:
        parts.append(f"खरीद मूल्य: {name_} {old:g} से {new:g}।" if hindi
                     else f"Buy price: {name_} {old:g} to {new:g}.")
    asked = set(drop_accounts)
    for held, _p in sync.same_as_typed:
        if held.account in asked:
            label = held.company or held.symbol
            parts.append(f"टाइप की गई होल्डिंग हटेगी: {label} {held.quantity:f}, खाता {held.account}।" if hindi
                         else f"Typed holding removed: {label} {held.quantity:f} in account {held.account}.")
    for p in sync.entries:
        if p.t1 > 0:
            parts.append(f"Unsettled: {p.item.name} {p.t1:f}, included in the total." if not hindi
                         else f"अनसेटल्ड: {p.item.name} {p.t1:f}, कुल में शामिल।")
        if p.pledged > 0:
            parts.append(f"Pledged: {p.item.name} {p.pledged:f}, not added." if not hindi
                         else f"गिरवी: {p.item.name} {p.pledged:f}, जोड़ा नहीं।")
        if p.mtf > 0:
            parts.append(f"Margin: {p.item.name} {p.mtf:f}, not added." if not hindi
                         else f"मार्जिन: {p.item.name} {p.mtf:f}, जोड़ा नहीं।")
        if p.discrepancy:
            parts.append(f"{name} reports a discrepancy for {p.item.name}." if not hindi
                         else f"{name} ने {p.item.name} पर विसंगति बताई है।")
    if sync.skipped:
        parts.append(("Not saved, no usable symbol: " if not hindi else "सेव नहीं होगी: ")
                     + _names(sync.skipped) + ".")
    return " ".join(parts) + (" सेव करूँ?" if hindi else " Save?")
