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


# ---- the price source choice (Task 5b). Whole sentences only; no company is named in any of these texts. ----------

PRICE_NAMES = {"zerodha": ("zerodha", "ज़ेरोधा", "जेरोधा"), "upstox": ("upstox", "अपस्टॉक्स", "अपस्टोक्स"),
               "google": ("google", "गूगल")}
USE_FORMS = ("use {n}", "use {n} karo", "use {n} for prices", "switch to {n}", "switch to {n} karo",
             "switch to {n} for prices", "{n} prices use karo", "{n} use karo", "{n} use करो", "{n} prices use करो")
LOGIN_FORMS = ("login {n}", "login {n} karo", "sign in {n}", "{n} login", "{n} login karo", "{n} sign in karo",
               "{n} लॉगिन", "{n} लॉगिन करो")
# The choice question: Friday asks once ever, and the answer is one of the "use" commands.
PRICE_CHOICE_ASK = ("For price alerts, a broker gives more current and accurate prices than Google Finance, which can be "
                    "up to 20 minutes late, but needs a sign-in each day. Say use Zerodha or use Google.",
                    "प्राइस अलर्ट के लिए ब्रोकर की कीमतें Google Finance से ताज़ा और सटीक होती हैं, जो 20 मिनट तक पुरानी हो "
                    "सकती है। पर ब्रोकर में हर दिन साइन-इन करना होता है। कहें use Zerodha या use Google।")
CHOICE_SAY = ("Say use Zerodha or use Google.", "कहें use Zerodha या use Google।")
CHOICE_NO = ("Okay, nothing changed. Say use Zerodha or use Google when you choose.",
             "ठीक है, कुछ नहीं बदला। चुनने के लिए कहें use Zerodha या use Google।")
PRICE_CHOSEN = {
    "google": ("Prices for alerts come from Google Finance, which can be up to 20 minutes late, with no daily sign-in.",
               "अलर्ट की कीमतें Google Finance से आएँगी, जो 20 मिनट तक पुरानी हो सकती हैं; हर दिन साइन-इन नहीं करना होगा।"),
    "zerodha": ("Zerodha is now the price choice from the next check. Until its price read is live, prices still come "
                "from Google Finance. Zerodha needs a sign-in each day, and I will ask once a day to open it.",
                "Zerodha अब कीमतों का चुनाव है। उसकी कीमत पढ़ने की सुविधा चालू होने तक कीमतें Google Finance से ही आएँगी। "
                "Zerodha में हर दिन साइन-इन होता है, और मैं रोज़ एक बार उसे खोलने के लिए पूछूँगी।"),
}
UPSTOX_NO = ("Upstox gives Friday no live prices, so it can't be the price choice. Nothing changed. Say use Zerodha or "
             "use Google.",
             "Upstox से Friday को लाइव कीमतें नहीं मिलतीं, इसलिए उसे कीमतों के लिए नहीं चुना जा सकता। कुछ नहीं बदला। "
             "कहें use Zerodha या use Google।")
UPSTOX_NO_LOGIN = ("Upstox has no price sign-in here. Say login Zerodha for Zerodha.",
                   "Upstox का यहाँ प्राइस साइन-इन नहीं है। Zerodha के लिए कहें login Zerodha।")
SIGNIN_ASK = ("Shall I open the Zerodha sign-in for today's prices?", "क्या मैं आज की कीमतों के लिए Zerodha साइन-इन खोलूँ?")
SIGNIN_NO = ("Okay. Google Finance is used for prices today.", "ठीक है। आज कीमतों के लिए Google Finance इस्तेमाल होगा।")
SIGNIN_OPENED = ("Sign in on the Zerodha page I opened.", "Zerodha के पेज पर साइन इन करें, जो मैंने खोल दिया है।")
SIGNIN_PENDING = ("Zerodha sign-in is still waiting for the browser.", "Zerodha साइन-इन अभी ब्राउज़र का इंतज़ार कर रहा है।")
SIGNIN_ALREADY = ("Zerodha is already signed in for today.", "Zerodha आज के लिए साइन-इन है।")
SIGNIN_DONE = ("Zerodha is signed in for today's prices.", "आज की कीमतों के लिए Zerodha साइन-इन है।")
SIGNIN_STOPPED = ("Zerodha sign-in stopped. Nothing changed.", "Zerodha साइन-इन रुका। कुछ नहीं बदला।")


def price_command(text: str):
    """("use", "zerodha" | "google" | "upstox") for "use zerodha", "switch to google" and the like; ("login", key) for
    "login zerodha" and the like; None for any other sentence (a near sentence is an ordinary request)."""
    sentence = " ".join(str(text or "").strip().lower().rstrip(".!?।").split())
    for key, names in PRICE_NAMES.items():
        for name in names:
            if sentence in {form.format(n=name) for form in USE_FORMS}:
                return ("use", key)
            if sentence in {form.format(n=name) for form in LOGIN_FORMS}:
                return ("login", key)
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
