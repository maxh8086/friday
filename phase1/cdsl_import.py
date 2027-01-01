"""CDSL companies to follow from demat mail (portfolio stage 3).

scan() reads CDSL's transaction mail from Gmail: the search, the sender and subject checks, and parse(), which reads
the one table in the mail's HTML and gives the (ISIN, name) pairs. A mail that breaks any layout rule is Unreadable as
a whole and is recorded nowhere. The sentences and the symbol lookup are here too: the local model suggests an NSE
symbol, and it is kept only when the quote sheet names the same company. Company names and mail text are never
logged, only error types.
"""

import logging
import re
from dataclasses import dataclass
from datetime import datetime
from email.utils import parseaddr
from html.parser import HTMLParser
from urllib.parse import quote

import google_auth
import hearing
import llama
import local_chat
import mail
import mail_explain
import portfolio_store
import price_source
import quotes
import settings
from instruments import Instrument

log = logging.getLogger(__name__)

SYMBOL = re.compile(r"[A-Z0-9&-]{1,20}")
COMMANDS = {"import demat mails", "import demat mail", "import my demat mails", "import cdsl mails",
            "demat mails import karo", "demat mail import karo", "डीमैट मेल इम्पोर्ट करो", "डीमैट मेल इंपोर्ट करो"}
ANSWERS = {
    "watchlist": "watchlist", "watch list": "watchlist", "add to watchlist": "watchlist", "वॉचलिस्ट": "watchlist",
    "portfolio": "portfolio", "add to portfolio": "portfolio", "पोर्टफोलियो": "portfolio",
    "neither": "neither", "none": "neither", "koi nahi": "neither", "कोई नहीं": "neither",
    "stop": "stop", "ruko": "stop", "bas": "stop", "रुको": "stop", "बस": "stop",
}

# Fixed sentences as (English, Devanagari) pairs.
ALLOW = ("Friday will read only mails from CDSL with the subject 'Transactions In Your Demat Account' "
         "from the last year. Allow?",
         "Friday सिर्फ़ CDSL की वे मेल पढ़ेगी जिनका विषय 'Transactions In Your Demat Account' है "
         "और जो पिछले एक साल की हैं। अनुमति दें?")
NOT_ALLOWED = ("Okay. Nothing was read.", "ठीक है। कुछ नहीं पढ़ा गया।")
UNAVAILABLE = ("The demat mails are unavailable right now.", "डीमैट मेल अभी उपलब्ध नहीं हैं।")
SUMMARY = ("Read {mails} demat mails. New companies: {new}.", "{mails} डीमैट मेल पढ़ीं। नई कंपनियाँ: {new}।")
UNREAD = ("Couldn't read the mails of: {dates}.", "इन तारीखों की मेल नहीं पढ़ी जा सकी: {dates}।")
NO_MORE = ("No companies are waiting.", "कोई कंपनी इंतज़ार में नहीं है।")
QUESTION = ("{name}: watchlist or portfolio?", "{name}: वॉचलिस्ट या पोर्टफोलियो?")
WATCHING = ("Following {name}. I'll tell you if it falls 10% from {price}.",
            "{name} को फ़ॉलो कर रही हूँ। {price} से 10% गिरने पर बताऊँगी।")
NO_ALERT = ("Following {name}. The drop alert is unavailable: I couldn't read a price.",
            "{name} को फ़ॉलो कर रही हूँ। गिरावट की सूचना उपलब्ध नहीं है: कीमत नहीं पढ़ी जा सकी।")
DROPPED = ("Okay, I won't ask about {name} again.", "ठीक है, {name} के बारे में फिर नहीं पूछूँगी।")
NO_SYMBOL = ("I couldn't find the NSE symbol for {name}, so I can't record it yet. It stays waiting.",
             "{name} का NSE सिंबल नहीं मिला, इसलिए अभी दर्ज नहीं कर सकती। यह इंतज़ार में रहेगी।")
HOW_MANY = ("{name}: how many shares, in which account, at what average price?",
            "{name}: कितने शेयर, किस खाते में, और औसत कीमत कितनी?")
STOPPED = ("Okay. Say 'import demat mails' to go on.", "ठीक है। आगे बढ़ने के लिए 'डीमैट मेल इम्पोर्ट करो' कहें।")
LOCKED = ("Private items are locked, so nothing was saved.", "निजी चीज़ें बंद हैं, इसलिए कुछ सेव नहीं हुआ।")
NOTICE = ("There are new companies from your demat mail.", "आपकी डीमैट मेल में नई कंपनियाँ हैं।")


class Unreadable(Exception):
    """The mail, or the reader for it, cannot give the companies. Nothing is recorded for that mail."""


@dataclass
class Scan:
    mail_ids: list          # the ids of the mails read this time
    companies: list         # (ISIN, name) pairs
    unreadable_dates: list  # the date of each mail that could not be read, as text


SENDER = "services@cdslindia.co.in"
SUBJECT = "Transactions In Your Demat Account"
QUERY = 'from:services@cdslindia.co.in subject:"Transactions In Your Demat Account" newer_than:1y'
HEADINGS = {"sr. no.", "company name", "isin", "quantity", "debit / credit"}   # the header texts, casefolded
DATE_HEADING = re.compile(r"date \S+ time")
ISIN_FORMAT = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")
DEBIT_CREDIT = ("Debit", "Credit")
LIMITED_WORD = re.compile(r"\b(?:LIMITED|LTD)\b", re.IGNORECASE)
LAYOUT_MESSAGE = "The table in this CDSL mail is not in a layout Friday reads."


class _Tables(HTMLParser):
    """Collects every table tag and, for the tables, the cells: rows of [tag, text] cells, in document order."""

    def __init__(self):
        super().__init__()
        self.opened = 0          # <table> start tags
        self.closed = 0          # </table> end tags
        self.rows = []
        self._depth = 0          # tables open now
        self._row = None
        self._cell = None        # [tag, text parts] of the cell being read

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.opened += 1
            self._depth += 1
        elif self._depth and tag == "tr":
            self._end_cell()
            self._row = []
            self.rows.append(self._row)
        elif self._depth and tag in ("th", "td"):
            self._end_cell()
            if self._row is None:
                self._row = []
                self.rows.append(self._row)
            self._cell = [tag, []]
            self._row.append(self._cell)

    def handle_endtag(self, tag):
        if tag == "table":
            self.closed += 1
            self._depth = max(0, self._depth - 1)
            self._end_cell()
            self._row = None
        elif tag == "tr":
            self._end_cell()
            self._row = None
        elif tag in ("th", "td"):
            self._end_cell()

    def handle_data(self, data):
        if self._cell is not None:
            self._cell[1].append(data)

    def _end_cell(self):
        self._cell = None


def _text(cell):
    """The cell's text with its whitespace collapsed."""
    return " ".join("".join(cell[1]).split())


def _company(text):
    """The name: up to and including the first whole word LIMITED or LTD; with neither, cut at the first "#" or " - "."""
    match = LIMITED_WORD.search(text)
    if match:
        text = text[:match.end()]
    else:
        cuts = [text.find(mark) for mark in ("#", " - ") if mark in text]
        if cuts:
            text = text[:min(cuts)]
    return text.strip()


def parse(plain: str, markup: str) -> list[tuple[str, str]]:
    """The (ISIN, name) pairs of one mail, read from its HTML only. Any breach of the layout rules raises Unreadable
    for the whole mail: never a partial list. Each ISIN is returned once, with its first name."""
    try:
        reader = _Tables()
        reader.feed(markup or "")
        reader.close()
    except Exception:
        raise Unreadable(LAYOUT_MESSAGE)
    if reader.opened != 1 or reader.closed != 1 or len(reader.rows) < 2:
        raise Unreadable(LAYOUT_MESSAGE)
    head, data = reader.rows[0], reader.rows[1:]
    if any(tag != "th" for tag, _text_parts in head):
        raise Unreadable(LAYOUT_MESSAGE)
    names = [_text(cell).casefold() for cell in head]
    if len(names) != 6:
        raise Unreadable(LAYOUT_MESSAGE)

    def column(match):
        found = [index for index, text in enumerate(names) if match(text)]
        if len(found) != 1:
            raise Unreadable(LAYOUT_MESSAGE)
        return found[0]

    at = {heading: column(lambda text, heading=heading: text == heading) for heading in HEADINGS}
    at["date"] = column(lambda text: DATE_HEADING.fullmatch(text) is not None)
    companies, seen = [], set()
    for cells in data:
        if len(cells) != len(head):
            raise Unreadable(LAYOUT_MESSAGE)
        texts = [_text(cell) for cell in cells]
        isin = texts[at["isin"]]
        if ISIN_FORMAT.fullmatch(isin) is None or texts[at["debit / credit"]] not in DEBIT_CREDIT:
            raise Unreadable(LAYOUT_MESSAGE)
        name = _company(texts[at["company name"]])
        if not name:
            raise Unreadable(LAYOUT_MESSAGE)
        if isin not in seen:
            seen.add(isin)
            companies.append((isin, name))
    return companies


def _header(payload, name):
    """The decoded value of one header of a mail payload, "" when it is missing."""
    for item in payload.get("headers") or []:
        if isinstance(item, dict) and str(item.get("name", "")).lower() == name.lower():
            return mail._decode(item.get("value"))
    return ""


def _arrived(item):
    """The arrival date of a mail as "05 Jan 2026", or "unknown date" when Gmail gives no usable time."""
    try:
        return datetime.fromtimestamp(int(item["internalDate"]) / 1000).strftime("%d %b %Y")
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return "unknown date"


def _search_ids():
    """The ids of every mail the search finds, all result pages, in the order Gmail gives them."""
    ids, token = [], None
    while True:
        params = [("q", QUERY), ("maxResults", "100")]
        if token:
            params.append(("pageToken", token))
        listing = google_auth.api(mail.LIST_URL, params, timeout=mail_explain.CALL_SECONDS)
        ids += [item["id"] for item in listing.get("messages") or [] if isinstance(item, dict)
                and isinstance(item.get("id"), str)]
        token = listing.get("nextPageToken")
        if not isinstance(token, str) or not token:
            return list(dict.fromkeys(ids))


def scan() -> Scan:
    """Reads the CDSL transaction mails not read before. A mail is taken only when its From address is exactly SENDER
    and its Subject starts with SUBJECT (either without case); other mails are ignored and not counted. A mail that
    parses is recorded with its companies; one that does not is only counted by its date. Google errors propagate."""
    known = portfolio_store.cdsl_mails()
    mail_ids, companies, unreadable_dates, seen = [], [], [], set()
    for mail_id in _search_ids():
        if mail_id in known:
            continue
        item = google_auth.api(f"{mail.LIST_URL}/{quote(mail_id, safe='')}", [("format", "full")],
                               timeout=mail_explain.CALL_SECONDS)
        payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
        _, address = parseaddr(_header(payload, "From"))
        subject = " ".join(_header(payload, "Subject").split()).casefold()
        if address.lower() != SENDER.lower() or not subject.startswith(SUBJECT.casefold()):
            continue
        try:
            found = parse(*mail_explain.parts(payload))
        except Unreadable:
            unreadable_dates.append(_arrived(item))
            continue
        mail_ids.append(mail_id)
        for isin, name in found:
            if isin not in seen:
                seen.add(isin)
                companies.append((isin, name))
    return Scan(mail_ids=mail_ids, companies=companies, unreadable_dates=unreadable_dates)


def _sentence(text) -> str:
    """Lowercase, final punctuation and extra spaces removed; a leading "friday" and a trailing "please" are dropped."""
    words = " ".join(str(text or "").lower().strip().rstrip(".!?।").split())
    words = re.sub(r"^friday[ ,]+", "", words)
    return re.sub(r" please$", "", words)


def command(text) -> bool:
    """True when the whole sentence asks to import the demat mails."""
    return _sentence(text) in COMMANDS


def answer_word(text):
    """"watchlist", "portfolio", "neither" or "stop" when the whole sentence is that answer, else None."""
    return ANSWERS.get(_sentence(text))


def _ask_model(name):
    """The local model's text for the NSE symbol of one company. Nothing else is sent."""
    model = settings.local_model()
    body = {"model": model, "stream": False, "temperature": 0,
            "messages": [{"role": "system",
                          "content": "Answer with the NSE trading symbol only, in capitals, nothing else."},
                         {"role": "user", "content": f"The NSE symbol of the company {name}."}],
            "chat_template_kwargs": {"enable_thinking": False}}
    with hearing.generating(model):
        reply = llama.reply(local_chat.request("/v1/chat/completions", body, timeout=local_chat.TIMEOUT_SECONDS))
    return reply["content"]


def symbol_for(name):
    """The Instrument for the company's NSE symbol, or None. The symbol is kept only when the quote sheet's name for it
    is the same company; any error gives None (only its type is logged)."""
    try:
        text = str(_ask_model(name) or "").strip().upper()
        if text.startswith("NSE:"):
            text = text[len("NSE:"):].strip()
        if not SYMBOL.fullmatch(text):
            return None
        item = Instrument("", "NSE:" + text, name)
        quote = quotes.get([item.symbol], portfolio_store.sheet_id()).get(item.symbol)
        if quote is None or not quote.name or not price_source.same_company(item, quote):
            return None
        return item
    except Exception as error:
        log.warning("CDSL symbol lookup stopped: %s", type(error).__name__)
        return None
