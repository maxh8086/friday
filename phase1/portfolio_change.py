"""Proposals for changes to holdings, levels and watches: checked against what the user said, read back, and written only
by apply(). Standard library and the portfolio store only.

- propose() never writes. Every number the model sends must be a number the user said (values compared, not text),
  so "450" never allows 45. The four digits of an account the user named are not a quantity or a price.
- readback() names the company, the account's last four digits and the old and new values, in one short spoken line.
- Refused carries an English and a Devanagari sentence that say what to do next.
"""

import math
import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation

import portfolio_store
from instruments import Instrument
from portfolio_report import indian
from quotes import IST

KINDS = ("holding", "levels", "watch", "unwatch")
USABLE_QUOTE = ("fresh", "closed")
DEFAULT_DROP = 10
DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
ACCOUNT_WORD = r"(?:account|a/c|acc|khata|khate|खाते|खाता)"
# The word first: "account 1234", "account number 1234", "a/c ending 1234", "last four digits 1234", "खाता 1234".
WORD_FIRST = re.compile(
    rf"(?:{ACCOUNT_WORD}[ ]*(?:number|no\.?|ending(?:[ ]+in)?)?|last[ ]+(?:four|4)[ ]+digits)[ ]*[:#-]?[ ]*"
    r"(?<!\d)(\d{4})(?!\d)",
    re.IGNORECASE)
# The digits first, only with nothing but spaces and "wale" between, and only when the word is not itself followed by
# four digits (then the word-first form above wins): "1234 wale account", "1234 account".
DIGITS_FIRST = re.compile(
    rf"(?<!\d)(\d{{4}})(?!\d)[ ]*(?:wale|waale|वाले|वाला)?[ ]*{ACCOUNT_WORD}"
    r"(?![ ]*(?:number|no\.?|ending(?:[ ]+in)?)?[ ]*[:#-]?[ ]*(?<!\d)\d{4}(?!\d))",
    re.IGNORECASE)
BARE_FOUR = re.compile(r"(?<!\d)\d{4}(?!\d)")
NUMBER = re.compile(r"\d+(?:\.\d+)?")
BACKUP_SENTENCES = {"backup portfolio", "portfolio backup", "portfolio backup karo", "backup portfolio karo",
                    "portfolio ka backup karo", "पोर्टफोलियो बैकअप", "पोर्टफोलियो बैकअप करो",
                    "पोर्टफोलियो का बैकअप करो"}
RESTORE_SENTENCES = {"restore portfolio", "portfolio restore", "portfolio restore karo", "restore portfolio karo",
                     "portfolio ka restore karo", "पोर्टफोलियो रिस्टोर", "पोर्टफोलियो रिस्टोर करो",
                     "पोर्टफोलियो का रिस्टोर करो"}
HINDI_NAME = {"quantity": "शेयरों की संख्या", "buy": "खरीद मूल्य", "sell": "बेचने का लक्ष्य",
              "drop": "गिरावट का प्रतिशत"}
ENGLISH_NAME = {"quantity": "quantity", "buy": "buy price", "sell": "sell target", "drop": "drop percent"}


class Refused(Exception):
    """The change is not proposed. Both sentences say what the user should do next."""

    def __init__(self, reply_en: str, reply_hi: str):
        super().__init__(reply_en)
        self.reply_en = reply_en
        self.reply_hi = reply_hi


@dataclass(frozen=True)
class Change:
    kind: str                      # holding, levels, watch or unwatch
    item: Instrument
    account: str = ""
    account_name: str = ""
    quantity: Decimal | None = None
    buy: float | None = None       # a holding may carry its average buy price too
    sell: float | None = None
    drop: float | None = None
    reference: float | None = None
    time: str = ""


def _clean(text: str) -> str:
    """Devanagari digits as ASCII, and thousands commas between digits removed: "२,८५०" becomes "2850"."""
    return re.sub(r"(?<=\d),(?=\d)", "", text.translate(DEVANAGARI_DIGITS))


def _plain(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _account_spans(text: str) -> list[tuple[int, int]]:
    """Spans of the account digits in the cleaned text: word-first matches, then digits-first ones."""
    spans = [match.span(1) for match in WORD_FIRST.finditer(text)]
    spans += [match.span(1) for match in DIGITS_FIRST.finditer(text)
              if not any(s <= match.span(1)[0] < e for s, e in spans)]
    return spans


def _account_span(text: str):
    """The span of the first account's four digits, or None. Word-first wins over digits-first."""
    word = [match.span(1) for match in WORD_FIRST.finditer(text)]
    if word:
        return word[0]
    digits = [match.span(1) for match in DIGITS_FIRST.finditer(text)]
    return digits[0] if digits else None


def account_from(text: str, accounts: dict[str, str]) -> str:
    """The four digits said with an account word, or a stored four digits, or a stored broker name. Else ""."""
    cleaned = _clean(text)
    span = _account_span(cleaned)
    if span is not None:
        return cleaned[span[0]:span[1]]
    for token in BARE_FOUR.findall(cleaned):
        if token in accounts:
            return token
    for key, name in accounts.items():
        if name and name.casefold() in text.casefold():
            return key
    return ""


def _said_numbers(said: str) -> list[Decimal]:
    """Every number the user said, except the digits of an account they named."""
    cleaned = _clean(said)
    for start, end in _account_spans(cleaned):
        cleaned = cleaned[:start] + " " * (end - start) + cleaned[end:]
    return [Decimal(token) for token in NUMBER.findall(cleaned)]


def _refuse_value(name: str):
    return Refused(f"That {ENGLISH_NAME.get(name, 'account')} isn't a valid number. Say it again in digits.",
                   f"यह {HINDI_NAME.get(name, 'खाता')} सही संख्या नहीं है। संख्या अंकों में फिर से बोलें।")


def _number(name: str, value):
    """A model argument as a finite Decimal, or None when absent. Bools, NaN, infinite and unparsable values refused."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        raise _refuse_value(name)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise _refuse_value(name)
        value = repr(value)
    elif isinstance(value, int):
        value = str(value)
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, str):
        try:
            number = Decimal(_clean(value).strip())
        except InvalidOperation as error:
            raise _refuse_value(name) from error
    else:
        raise _refuse_value(name)
    if not number.is_finite():
        raise _refuse_value(name)
    return number


def _check_range(name: str, number: Decimal | None):
    if number is None:
        return
    if name == "quantity":
        if number < 0 or number.normalize().as_tuple().exponent < -4:
            raise _refuse_value(name)
    elif name == "drop":
        if not 0 < number < 100:
            raise _refuse_value(name)
    elif number <= 0:
        raise _refuse_value(name)


def _same_company(holding, item: Instrument) -> bool:
    return (bool(item.isin) and holding.isin == item.isin) or holding.symbol == item.symbol


def _held(item: Instrument, account: str) -> Decimal:
    return sum((h.quantity for h in portfolio_store.holdings()
                if h.account == account and _same_company(h, item)), Decimal("0"))


def _clock(moment) -> str:
    if moment is None:
        return ""
    moment = moment.replace(tzinfo=IST) if moment.tzinfo is None else moment.astimezone(IST)
    return moment.strftime("%H:%M")


def _digits_key(value, accounts: dict[str, str]) -> str:
    if isinstance(value, bool):
        raise Refused("I didn't catch which account. Say its last four digits again.",
                      "मुझे खाता समझ नहीं आया। खाते के आखिरी चार अंक फिर से बोलें।")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = _clean(str(value)).strip()
    if re.fullmatch(r"\d{4}", text):
        return text
    return account_from(text, accounts)


def propose(kind: str, item: Instrument, args: dict, said: str, quote=None, accounts: dict[str, str] | None = None
            ) -> Change:
    """The change the model asked for, checked. Raises Refused. Writes nothing."""
    if kind not in KINDS:
        raise Refused("Friday can't make that change.", "Friday यह बदलाव नहीं कर सकता।")
    if accounts is None:
        accounts = portfolio_store.accounts()
    args = args or {}
    buy_key = "buy_price" if kind == "holding" else "buy"
    quantity = _number("quantity", args.get("quantity")) if kind == "holding" else None
    buy = _number("buy", args.get(buy_key)) if kind in ("holding", "levels") else None
    sell = _number("sell", args.get("sell")) if kind == "levels" else None
    drop = _number("drop", args.get("drop_percent")) if kind == "watch" else None
    for name, number in (("quantity", quantity), ("buy", buy), ("sell", sell), ("drop", drop)):
        _check_range(name, number)

    if kind == "holding" and quantity is None and buy is None:
        raise Refused("What should change: the quantity or the average buy price?",
                      "क्या बदलना है: शेयरों की संख्या या खरीद मूल्य?")
    if kind == "levels" and buy is None and sell is None:
        raise Refused("Which level, and at what price: the buy level or the sell target?",
                      "कौन सा स्तर, और किस भाव पर: खरीद का स्तर या बेचने का लक्ष्य?")

    pool = _said_numbers(said)
    for name, number in (("quantity", quantity), ("buy", buy), ("sell", sell), ("drop", drop)):
        if number is None:
            continue
        if number not in pool:
            shown = _plain(number)
            raise Refused(f"I didn't hear {shown} in what you said. Say the number again in digits.",
                          f"मैंने {shown} नहीं सुना। संख्या अंकों में फिर से बोलें।")
        pool.remove(number)

    said_key = account_from(said, accounts)
    account = ""
    if kind == "holding":
        given = args.get("account")
        if given is not None and str(given).strip():
            key = _digits_key(given, accounts)
            if not key or key != said_key:
                raise Refused("I didn't catch which account. Say its last four digits again.",
                              "मुझे खाता समझ नहीं आया। खाते के आखिरी चार अंक फिर से बोलें।")
            account = key
        else:
            account = said_key or (next(iter(accounts)) if len(accounts) == 1 else "")

    if kind == "watch":
        if quote is None or quote.status not in USABLE_QUOTE or quote.price is None or quote.time is None \
                or not math.isfinite(quote.price) or quote.price <= 0:
            raise Refused(f"I can't read {item.name}'s price right now, so no watch was set. Try again when prices "
                          "are back.",
                          f"{item.name} का भाव अभी नहीं मिल रहा, इसलिए वॉच नहीं लगी। थोड़ी देर बाद फिर कोशिश करें।")
        return Change("watch", item, drop=float(drop) if drop is not None else float(DEFAULT_DROP),
                      reference=float(quote.price), time=_clock(quote.time))
    if kind == "unwatch":
        return Change("unwatch", item)
    if kind == "levels":
        return Change("levels", item, buy=float(buy) if buy is not None else None,
                      sell=float(sell) if sell is not None else None)
    return Change("holding", item, account=account, account_name=accounts.get(account, "") if account else "",
                  quantity=quantity, buy=float(buy) if buy is not None else None)


def _line(change: Change, hindi: bool) -> str:
    name = change.item.name
    parts = []
    if change.kind == "holding":
        if change.quantity is not None:
            old = _held(change.item, change.account)
            last4 = change.account[-4:]
            if hindi:
                parts.append(f"{name}, खाता {last4}: अभी {_plain(old)}, सेव होने पर {_plain(change.quantity)} शेयर।")
            else:
                parts.append(f"{name}, account ending {last4}: {_plain(old)} now, "
                             f"{_plain(change.quantity)} after this.")
        if change.buy is not None:
            parts.append(_level_line(name, "average buy price", "खरीद मूल्य", change.buy,
                                     _old_level(change.item, "buy"), hindi))
    elif change.kind == "levels":
        if change.sell is not None:
            parts.append(_level_line(name, "sell target", "बेचने का लक्ष्य", change.sell,
                                     _old_level(change.item, "sell"), hindi))
        if change.buy is not None:
            parts.append(_level_line(name, "buy level", "खरीद का स्तर", change.buy,
                                     _old_level(change.item, "buy"), hindi))
    elif change.kind == "watch":
        trigger = indian(round(change.reference * (1 - change.drop / 100), 2))
        reference = indian(change.reference)
        drop = _plain(Decimal(str(change.drop)))
        if hindi:
            parts.append(f"{name} पर वॉच: {change.time} पर {reference} से शुरू; {drop}% नीचे का स्तर {trigger}। "
                         "भाव के अलर्ट अभी नहीं बने हैं, इसलिए मैं खुद नहीं बताऊँगी।")
        else:
            parts.append(f"Watch {name} from {reference} at {change.time}; {drop}% lower is {trigger}. "
                         "Price alerts aren't built yet, so I won't tell you on my own.")
    else:
        parts.append(f"{name} की वॉच बंद होगी।" if hindi else f"Stop watching {name}.")
    return " ".join(parts)


def _old_level(item: Instrument, which: str):
    level = portfolio_store.levels().get(item.symbol)
    if level is None:
        return None
    return level.buy if which == "buy" else level.sell


def _level_line(name, label_en, label_hi, new, old, hindi) -> str:
    if hindi:
        text = f"{name} का {label_hi} {indian(new)}"
        return text + (f" (पहले {indian(old)})" if old is not None else "") + "।"
    text = f"{name} {label_en} {indian(new)}"
    return text + (f" (was {indian(old)})" if old is not None else "") + "."


def readback(changes: list[Change], hindi: bool) -> str:
    """One spoken line per change, ending with the question that asks for a yes."""
    lines = [_line(change, hindi) for change in changes]
    return " ".join(lines) + (" Save करूँ?" if hindi else " Save?")


def apply(changes: list[Change]) -> None:
    """Writes every change. Checks them all first, so a holding with no account writes nothing."""
    for change in changes:
        if change.kind not in KINDS:
            raise ValueError(f"unknown change kind: {change.kind}")
        if change.kind == "holding" and change.quantity is not None and not change.account:
            raise ValueError("a holding needs an account")
        if change.kind == "watch" and (change.reference is None or not change.time):
            raise ValueError("a watch needs a reference price and a time")
    for change in changes:
        if change.kind == "holding":
            if change.quantity is not None:
                portfolio_store.set_holding(change.item, change.account, change.quantity, change.account_name)
            if change.buy is not None:
                portfolio_store.set_levels(change.item, change.buy, None)
        elif change.kind == "levels":
            portfolio_store.set_levels(change.item, change.buy, change.sell)
        elif change.kind == "watch":
            portfolio_store.set_watch(change.item, change.reference, change.time, change.drop)
        else:
            portfolio_store.unwatch(change.item.symbol)


def saved_line(changes: list[Change], hindi: bool) -> str:
    names = list(dict.fromkeys(change.item.name for change in changes))
    if hindi:
        return "सेव हो गया: " + ", ".join(names) + "।"
    return "Saved: " + ", ".join(names) + "."


def command(text: str) -> str | None:
    """"backup" or "restore" when the whole sentence is one of the known commands, else None."""
    sentence = " ".join(text.strip().lower().rstrip(".!?।").split())
    if sentence in BACKUP_SENTENCES:
        return "backup"
    if sentence in RESTORE_SENTENCES:
        return "restore"
    return None
