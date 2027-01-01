"""Friday's portfolio store: the companies the user confirmed, accounts, holdings, levels, watches and the id of its
quote sheet, the CDSL follows (mails and companies) and this PC's CDSL permission. Standard library only.

- The file is data\\portfolio.bin, encrypted with Windows DPAPI for the current user (google_auth.protect).
- A damaged or unreadable file raises StoreError and is never overwritten.
- Writes go to a temporary file first, then replace the real one.
- `revision` counts every change to the exported content. `backup_revision` is the revision last backed up; it is
  local only and never exported.
"""

import copy
import datetime
import json
import math
import os
import shutil
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

import google_auth
from instruments import Instrument, normal_words

FILE = google_auth.DATA / "portfolio.bin"   # read at call time; tests point it at a temporary folder
VERSION = 2
SHEET_TITLE = "Friday quotes"
EXPORTED = ("instruments", "accounts", "holdings", "levels", "watches", "follows", "revision")
CHOICES = ("", "watchlist", "portfolio", "neither", "known")
CHOOSABLE = ("watchlist", "portfolio", "neither")


class StoreError(Exception):
    """Its message is safe to show: the file could not be read or written. The file is left as it was."""


@dataclass(frozen=True)
class Holding:
    account: str
    isin: str
    symbol: str
    company: str
    quantity: Decimal
    as_of: str
    average: float | None = None   # the broker's average buy price, for a synced holding only


@dataclass(frozen=True)
class Levels:
    symbol: str
    buy: float | None
    sell: float | None


@dataclass(frozen=True)
class Watch:
    symbol: str
    reference: float
    time: str
    drop_percent: float
    state: str = "armed"


@dataclass(frozen=True)
class Follow:
    isin: str
    name: str
    symbol: str


def _empty():
    return {"version": VERSION, "sheet_id": "", "instruments": {}, "accounts": {}, "holdings": [], "levels": {},
            "watches": {}, "follows": {"mails": [], "companies": {}}, "revision": 0, "backup_revision": 0}


def _bad():
    return StoreError("Friday couldn't read its portfolio file, so it was left as it is.")


def _positive(value):
    """A finite number greater than 0. A bool, a text number such as "NaN", or a number too large for a float is not."""
    if isinstance(value, bool):
        raise _bad()
    number = float(value)   # OverflowError for a huge int; ValueError for junk text
    if not math.isfinite(number) or number <= 0:
        raise _bad()
    return value


def _check(data):
    """Raises StoreError unless the data has the shape the store writes."""
    if not isinstance(data, dict):
        raise _bad()
    for key in ("instruments", "accounts", "levels", "watches"):
        if not isinstance(data.get(key), dict):
            raise _bad()
    if not isinstance(data.get("holdings"), list):
        raise _bad()
    if not isinstance(data.get("revision"), int) or isinstance(data["revision"], bool) or data["revision"] < 0:
        raise _bad()
    follows = data.get("follows")
    if not isinstance(follows, dict) or not isinstance(follows.get("mails"), list) \
            or not isinstance(follows.get("companies"), dict):
        raise _bad()
    if not all(isinstance(mail_id, str) for mail_id in follows["mails"]):
        raise _bad()
    for isin, fields in follows["companies"].items():
        if not isinstance(isin, str) or not isinstance(fields, dict) or set(fields) != {"name", "symbol", "choice"}:
            raise _bad()
        if not all(isinstance(fields[key], str) for key in ("name", "symbol", "choice")) \
                or fields["choice"] not in CHOICES:
            raise _bad()
    try:
        for symbol, fields in data["instruments"].items():
            if not isinstance(symbol, str) or not symbol or not isinstance(fields, dict):
                raise _bad()
            if not isinstance(fields["isin"], str) or not isinstance(fields["name"], str):
                raise _bad()
            if not isinstance(fields["etf"], bool):
                raise _bad()
        for number, name in data["accounts"].items():
            if not isinstance(number, str) or not isinstance(name, str):
                raise _bad()
        for entry in data["holdings"]:
            _positive(entry["quantity"])
            Decimal(entry["quantity"])
            for field in ("account", "isin", "symbol", "company", "as_of"):
                if not isinstance(entry[field], str):
                    raise _bad()
            if entry.get("average") is not None:
                _positive(entry["average"])
        for fields in data["levels"].values():
            for side in ("buy", "sell"):
                if fields[side] is not None:
                    _positive(fields[side])
        for fields in data["watches"].values():
            _positive(fields["reference"])
            _positive(fields["drop_percent"])
            if not isinstance(fields["time"], str) or not isinstance(fields["state"], str):
                raise _bad()
        if "alerts" in data:
            alerts = data["alerts"]
            if not isinstance(alerts, dict) or not isinstance(alerts.get("closed_on"), str):
                raise _bad()
            if not isinstance(alerts.get("fired"), list) or not isinstance(alerts.get("waiting"), list):
                raise _bad()
            if not all(isinstance(key, str) for key in alerts["fired"]):
                raise _bad()
            if not all(isinstance(item, dict) for item in alerts["waiting"]):
                raise _bad()
    except (KeyError, TypeError, ValueError, OverflowError, InvalidOperation) as error:
        raise _bad() from error


def float_or_none(value):
    return None if value is None else float(value)


def load():
    """The stored data, or an empty store when there is no file yet. A version 1 file gets empty stage 2 parts."""
    if not FILE.exists():
        return _empty()
    try:
        data = json.loads(google_auth.unprotect(FILE.read_bytes()).decode("utf-8"))
    except (OSError, ValueError, google_auth.GoogleError) as error:
        raise _bad() from error
    if not isinstance(data, dict) or not isinstance(data.get("instruments"), dict):
        raise _bad()
    for key, default in (("accounts", {}), ("holdings", []), ("levels", {}), ("watches", {}),
                         ("follows", {"mails": [], "companies": {}}),
                         ("revision", 0), ("backup_revision", 0), ("synced_at", {})):
        data.setdefault(key, default)
    if not isinstance(data.get("backup_revision"), int) or not isinstance(data.get("synced_at"), dict):
        raise _bad()
    data.setdefault("sheet_id", "")
    _check(data)
    return data


def save(data):
    """Encrypts and writes the whole store: a temporary file first, then replaces the real one."""
    data["version"] = VERSION
    try:
        payload = google_auth.protect(json.dumps(data).encode("utf-8"))
        FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary = FILE.with_name(FILE.name + ".tmp")
        temporary.write_bytes(payload)
        os.replace(temporary, FILE)
    except (OSError, google_auth.GoogleError) as error:
        raise StoreError("Friday couldn't save its portfolio file.") from error


def _exported_text(data):
    return json.dumps({key: data[key] for key in EXPORTED}, sort_keys=True)


def _change(mutate):
    """Loads, applies `mutate`, and saves. Any change to the exported content raises the revision by 1."""
    data = load()
    before = _exported_text(data)
    mutate(data)
    if _exported_text(data) != before:
        data["revision"] += 1
    save(data)


def _record(data, item):
    data["instruments"][item.symbol] = {"isin": item.isin, "name": item.name, "etf": item.etf}


def known():
    """Every confirmed company, in the order they were confirmed."""
    return [Instrument(isin=fields.get("isin", ""), symbol=symbol, name=fields.get("name", ""),
                       etf=bool(fields.get("etf", False)))
            for symbol, fields in load()["instruments"].items()]


def confirm(item):
    """Keeps a company the user confirmed. Confirming the same symbol again replaces its entry."""
    _change(lambda data: _record(data, item))


def sheet_id():
    """The id of Friday's quote sheet. It is created the first time, then kept."""
    data = load()
    if not data["sheet_id"]:
        data["sheet_id"] = google_auth.sheet_create(SHEET_TITLE)
        save(data)
    return data["sheet_id"]


def accounts():
    """Last four digits of each account to its broker name."""
    return dict(load()["accounts"])


def holdings():
    """Every holding, one per account and company."""
    return [Holding(account=h["account"], isin=h["isin"], symbol=h["symbol"], company=h["company"],
                    quantity=Decimal(h["quantity"]), as_of=h["as_of"],
                    average=float_or_none(h.get("average")))
            for h in load()["holdings"]]


def levels():
    """The buy and sell levels per company, keyed by symbol."""
    return {symbol: Levels(symbol=symbol, buy=float_or_none(fields["buy"]), sell=float_or_none(fields["sell"]))
            for symbol, fields in load()["levels"].items()}


def watches():
    """The watch on each company, keyed by symbol."""
    return {symbol: Watch(symbol=symbol, reference=float(fields["reference"]), time=fields["time"],
                          drop_percent=float(fields["drop_percent"]), state=fields["state"])
            for symbol, fields in load()["watches"].items()}


def set_holding(item, account, quantity, account_name=""):
    """Sets the quantity held in one account. Zero removes the holding. Records the company and the account name."""
    quantity = Decimal(quantity)
    if quantity < 0:
        raise ValueError("A holding quantity can't be negative.")
    def mutate(data):
        _record(data, item)
        if account_name:
            data["accounts"][account] = account_name
        # the same share is one holding: a typed one (no ISIN) matches by symbol, a synced one by ISIN or symbol
        data["holdings"] = [h for h in data["holdings"]
                            if not (h["account"] == account and (h["symbol"] == item.symbol
                                                                 or (item.isin and h["isin"] == item.isin)))]
        if quantity:
            data["holdings"].append({"account": account, "isin": item.isin, "symbol": item.symbol,
                                     "company": item.name, "quantity": str(quantity),
                                     "as_of": datetime.date.today().isoformat()})
    _change(mutate)


def synced_at(account):
    """When the account was last synced from its broker, "YYYY-MM-DD HH:MM" local time. Not exported. "" if never."""
    return load().get("synced_at", {}).get(account, "")


def synced_times():
    """Every synced account to its sync time, for the source line of a summary."""
    return dict(load().get("synced_at", {}))


def apply_sync(account, sync, drop_accounts, when):
    """Writes one broker account in one revision: its holdings are replaced by the sync's entries (the gone ones drop
    out), the typed duplicates of the accounts in drop_accounts (and only those) are removed, the buy level comes from the sync's buys (the sell
    level and watches are kept), and the sync time is kept on this PC only. `sync` is a broker_sync.Sync; it is used by
    its attributes here, so this module does not import it."""
    today = datetime.date.today().isoformat()

    def mutate(data):
        asked = set(drop_accounts)
        dropped = {(h.account, h.symbol) for h, _ in sync.same_as_typed if h.account in asked}
        data["holdings"] = [h for h in data["holdings"]
                            if h["account"] != account and (h["account"], h["symbol"]) not in dropped]
        for proposed in sync.entries:
            _record(data, proposed.item)
            entry = {"account": account, "isin": proposed.item.isin, "symbol": proposed.item.symbol,
                     "company": proposed.item.name, "quantity": str(proposed.quantity), "as_of": today}
            if proposed.average is not None:
                entry["average"] = repr(float(proposed.average))
            data["holdings"].append(entry)
        for item, buy in sync.buys:
            _record(data, item)
            old = data["levels"].get(item.symbol, {"buy": None, "sell": None})
            data["levels"][item.symbol] = {"buy": buy, "sell": old["sell"]}
        data.setdefault("synced_at", {})[account] = when
    _change(mutate)


def set_levels(item, buy, sell):
    """Sets the buy and/or sell level. None keeps the old value."""
    def mutate(data):
        _record(data, item)
        old = data["levels"].get(item.symbol, {"buy": None, "sell": None})
        data["levels"][item.symbol] = {"buy": old["buy"] if buy is None else buy,
                                       "sell": old["sell"] if sell is None else sell}
    _change(mutate)


def set_watch(item, reference, time, drop_percent):
    """Sets the watch on a company. It starts armed."""
    def mutate(data):
        _record(data, item)
        data["watches"][item.symbol] = {"reference": reference, "time": time,
                                        "drop_percent": drop_percent, "state": "armed"}
    _change(mutate)


def unwatch(symbol):
    """Removes the watch on a company. True when there was one."""
    removed = []

    def mutate(data):
        removed.append(data["watches"].pop(symbol, None) is not None)
    _change(mutate)
    return removed[0]


def export():
    """The content a backup holds: everything except the local sheet id and the backup revision."""
    data = load()
    return json.loads(json.dumps({key: data[key] for key in EXPORTED}))


def restore(data):
    """Replaces the store with a backup. Validates first; the old file is copied aside before anything is written.
    A local sheet id is kept; the backup revision becomes the restored revision. A backup from before the follows
    existed is read as no follows. The caller's dict is not changed."""
    incoming = copy.deepcopy(data)
    if isinstance(incoming, dict):
        incoming.setdefault("follows", {"mails": [], "companies": {}})
    _check(incoming)
    if any(key not in incoming for key in EXPORTED):
        raise _bad()
    current = load() if FILE.exists() else _empty()
    if FILE.exists():
        shutil.copyfile(FILE, FILE.with_name(FILE.name + ".before-restore"))
    restored = {key: incoming[key] for key in EXPORTED}
    restored["sheet_id"] = current["sheet_id"]
    restored["synced_at"] = current.get("synced_at", {})      # this PC's own sync times; never in a backup
    restored["cdsl_allowed"] = current.get("cdsl_allowed", False)   # this PC's own permission; never in a backup
    if "alerts" in current:
        restored["alerts"] = current["alerts"]                 # this PC's own alert state; never in a backup
    restored["backup_revision"] = incoming["revision"]
    save(restored)


def alert_state():
    """The price alert state: keys already fired, alerts waiting to be told, and the day the closing line was said.
    Local to this PC: never exported, and it does not change the revision."""
    return json.loads(json.dumps(load().get("alerts", {"fired": [], "waiting": [], "closed_on": ""})))


def save_alert_state(state):
    """Saves the price alert state. See alert_state."""
    data = load()
    data["alerts"] = json.loads(json.dumps(state))
    save(data)


def revision():
    """The revision of the exported content."""
    return load()["revision"]


def backup_revision():
    """The revision last backed up (or restored)."""
    return load()["backup_revision"]


def mark_backed_up(revision):
    """Records that the backup holds this revision."""
    data = load()
    data["backup_revision"] = revision
    save(data)


# --- CDSL follows (stage 3): the mails read and the companies the user chooses to follow. This PC's permission is
# local: never exported, and it does not change the revision.

def cdsl_allowed():
    """Whether this PC may read CDSL's transaction mail. Off until the user allows it here."""
    return bool(load().get("cdsl_allowed", False))


def allow_cdsl():
    """Allows CDSL's transaction mail to be read on this PC."""
    data = load()
    data["cdsl_allowed"] = True
    save(data)


def cdsl_mails():
    """The ids of the CDSL mails already read."""
    return set(load()["follows"]["mails"])


def add_cdsl(mail_ids, companies):
    """Records the mail ids read (no duplicates) and the companies they name, as (ISIN, name) pairs. An ISIN already
    followed is left as it is. A new company is "known" when its ISIN or its name words match a confirmed company or a
    holding; otherwise it waits for the user's choice. Returns how many new companies are waiting."""
    waiting = []

    def mutate(data):
        follows = data["follows"]
        for mail_id in mail_ids:
            if mail_id not in follows["mails"]:
                follows["mails"].append(mail_id)
        isins = {fields["isin"] for fields in data["instruments"].values()} | {h["isin"] for h in data["holdings"]}
        words = [normal_words(fields["name"]) for fields in data["instruments"].values()]
        words += [normal_words(h["company"]) for h in data["holdings"]]
        for isin, name in companies:
            if isin in follows["companies"]:
                continue
            same = bool(isin and isin in isins) or bool(normal_words(name) and normal_words(name) in words)
            choice = "known" if same else ""
            follows["companies"][isin] = {"name": name, "symbol": "", "choice": choice}
            if not choice:
                waiting.append(isin)
    _change(mutate)
    return len(waiting)


def waiting_companies():
    """The (ISIN, name) pairs still waiting for the user's choice, in the order added."""
    return [(isin, fields["name"]) for isin, fields in load()["follows"]["companies"].items() if fields["choice"] == ""]


def choose(isin, choice, symbol=""):
    """Records the user's choice for a company: watchlist, portfolio or neither. An unknown ISIN raises KeyError."""
    if choice not in CHOOSABLE:
        raise ValueError("A CDSL choice is watchlist, portfolio or neither.")

    def mutate(data):
        companies = data["follows"]["companies"]
        if isin not in companies:
            raise KeyError(isin)
        companies[isin]["choice"] = choice
        if symbol:
            companies[isin]["symbol"] = symbol
    _change(mutate)


def followed():
    """The companies the user chose to watch or hold, in the order added."""
    return [Follow(isin=isin, name=fields["name"], symbol=fields["symbol"])
            for isin, fields in load()["follows"]["companies"].items() if fields["choice"] in ("watchlist", "portfolio")]
