"""Portfolio questions, answered by the local model with read-only and change tools, and checked before they are said.

- match() routes a turn: strong (portfolio words or a confirmed company), weak (market words or a listed company),
  or None.
- run() answers one turn. The model sees only the tool results. Every price, change, level, total and time in the
  reply is written by this code (portfolio_report for holdings, portfolio_change for proposals). A model reply is used
  only for a market or quote turn where each of its numbers is in the facts and it gives no advice.
- The change tools (set_holding, set_levels, watch, unwatch) write nothing. Each call is proposed through
  portfolio_change.propose(); all the proposals of one turn are read back together and saved only after a yes.
- Errors from the sheet or the store become a plain "unavailable" line. local_chat.LocalError
  propagates: the server answers it.
- Nothing here sends data anywhere but the local model (local_chat.request); there is no web search.
"""

import re
from dataclasses import dataclass, field
from decimal import Decimal

import google_auth
import hearing
import hindi
import hindi_replies
import instruments
import llama
import local_chat
import portfolio_change
import portfolio_report
import portfolio_store
import private_items
import quotes
from instruments import Instrument
from portfolio_report import indian
from quotes import Quote

MAX_ROUNDS = 3
STRONG_TERMS = r"portfolio|holdings?|demat|sell\s+price|buy\s+price|पोर्टफोलियो"
WEAK_TERMS = r"market|shares?|stock|nifty|sensex|शेयर|बाज़ार"
STRONG = re.compile(rf"(?<![a-z0-9])(?:{STRONG_TERMS})(?![a-z0-9])")
PORTFOLIO = re.compile(r"(?<![a-z0-9])(?:portfolio|holdings?|demat|पोर्टफोलियो)(?![a-z0-9])")
WEAK = re.compile(rf"(?<![a-z0-9])(?:{WEAK_TERMS})(?![a-z0-9])")
ADVICE = re.compile(r"(?<![a-z])(?:buy|sell|hold|khareed|kharid|becho|bech|recommend|advice|suggest|target"
                    r"|stop.?loss|should|salah)|खरीद|बेच|सलाह")
TOKEN = re.compile(r"[a-z0-9&]+")
NUMBER = re.compile(r"\d+(?:\.\d+)?")
CLOCK = re.compile(r"\b\d{1,2}:\d{2}\b")
INDEX_LABEL = re.compile(r"nifty\s*50", re.IGNORECASE)
STOP_WORDS = {"limited", "ltd", "india", "indian", "the"}
DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
INDEX_LABELS = {quotes.NIFTY: "NIFTY 50", quotes.SENSEX: "SENSEX"}

# Fixed strings: (English, Devanagari). The Devanagari form is used when the question is Hindi or Hinglish.
UNLOCK_ASK = ("That needs private items, which are locked. Unlock now?",
              "यह private जानकारी अभी बंद है। Unlock करूँ?")
SENSEX_ASK = ("Did you mean Sensex?", "क्या आपका मतलब Sensex था?")
NOT_READY = ("The local model is not ready, so I can't answer that yet.",
             "लोकल मॉडल तैयार नहीं है, इसलिए अभी जवाब नहीं दे सकता।")
ASK_NAME = ("I couldn't read a price from that. Say the company name again.",
            "उससे भाव नहीं मिला। कंपनी का नाम फिर से बोलें।")
WHICH_ONE = ("Which one do you mean: {names}?", "आप कौन सी कंपनी कह रहे हैं: {names}?")
DO_YOU_MEAN = ("Do you mean {label}? Say yes to add it to your companies.",
               "क्या आपका मतलब {label} है? अपनी कंपनियों में जोड़ने के लिए हाँ बोलें।")
NOT_FOUND = ("I couldn't find {spoken}. Say its exchange symbol.",
             "मुझे {spoken} नहीं मिला। उसका एक्सचेंज सिंबल बोलें।")
UNAVAILABLE_NOW = ("Quotes are unavailable right now: {why}", "अभी भाव उपलब्ध नहीं हैं: {why}")
UNAVAILABLE = ("{label}: unavailable{reason}.{last}", "{label}: उपलब्ध नहीं{reason}।{last}")
LAST_QUOTE = (" Last quote {clock}.", " आखिरी भाव {clock}।")
NONE_HELD = ("No holdings are stored yet. Say a company, how many shares and the account's last four digits to add one.",
             "अभी कोई होल्डिंग सेव नहीं है। कंपनी, शेयरों की संख्या और खाते के आखिरी चार अंक बोलकर एक जोड़ें।")
ACCOUNT_ASK = ("Which demat account? Say its last four digits.",
               "कौन सा डीमैट खाता है? उसके आखिरी चार अंक बोलें।")
CHANGE_ANSWER = "Proposed. Nothing is saved until the user says yes."
PRICE_WORDS = re.compile(r"(?<![a-z0-9])(?:price|bhav|shares?|stock|rate|quote|haal|keemat|kimat|level|points)"
                         r"(?![a-z0-9])|भाव|प्राइस|कीमत|शेयर|हाल")
INDEX_WORDS = re.compile(r"(?<![a-z0-9])(?:nifty|sensex|market)(?![a-z0-9])|बाज़ार")
SENSEX_SOUND = "snsks"             # the sound key of "sensex" (see _sound)
HINDI_ROMAN = frozenset({"ka", "ki", "ke", "kya", "hai", "kaisa", "kaisi", "mera", "meri", "batao", "bhav", "haal",
                         "kitna"})
UNLOCK_SENTENCES = {"unlock", "yes unlock", "haan kholo", "हाँ खोलो", "हां खोलो", "खोलो", "kholo", "unlock karo",
                    "unlock करो"}
CHANGE = re.compile(
    r"(?<![a-z0-9])(?:sell\s+target|buy\s+price|average\s+(?:price|cost)|watch\s*list)(?![a-z0-9])"
    r"|(?<![a-z0-9])track\s+kar"
    r"|\d+(?:\.\d+)?\s*(?:shares?|units?|शेयर)(?![a-z0-9])"
    r"|(?<![a-z0-9])mere\s+paas\s+\d"
    r"|मेरे\s+पास\s+\d|खरीद\s+भाव|सेल\s+टारगेट|बेचने\s+का\s+(?:लक्ष्य|टारगेट)"
    r"|(?<![a-z0-9])i\s+have\s+\d+(?:\.\d+)?\s+[a-z&]+(?:\s+[a-z&]+)?\s+shares?(?![a-z0-9])"
    r"|(?<![a-z0-9])account\s+\d{4}(?!\d)|खाता\s+\d{4}(?!\d)"
    r"|(?<![a-z0-9])\d+(?:\.\d+)?\s*(?:pe|par|पर)\s+(?:aa\s*jaaye|aa\s*jaye|aa\s*jay|aa\s*jae|aaye|aye|आए|आ\s*जाए)"
    r"(?![a-z])")
PERCENT = re.compile(
    r"\d+(?:\.\d+)?\s*(?:%|percent|per\s*cent)\s*(?:\S+\s+)?(?:niche|neeche|below|down|गिर|नीचे)"
    r"|(?:niche|neeche|below|down|गिर|नीचे)\s+(?:\S+\s+)?\d+(?:\.\d+)?\s*(?:%|percent|per\s*cent)")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")
STATUS_WORD = re.compile(r"\b(?:fresh|stale)\b|\bstatus\s+(?:fresh|stale|closed|unavailable)\b")
CHANGE_TOOLS = {"set_holding": "holding", "set_levels": "levels", "watch": "watch", "unwatch": "unwatch"}
SYMBOL_FORM = re.compile(r"(?:(NSE|BOM):)?([A-Z0-9&_-]+)")   # NSE:BEL, a bare BEL (NSE), BOM:500049

SYMBOL = {"type": "string", "description": "the exchange symbol, like NSE:BEL; only needed for a company not yet "
                                           "confirmed"}
STOCK_TOOL = {"type": "function", "function": {
    "name": "stock_status",
    "description": "Last price, change and quote time of one company the user named.",
    "parameters": {"type": "object", "properties": {
        "name": {"type": "string", "description": "company name or symbol, as the user said it"},
        "symbol": SYMBOL},
        "required": ["name"]}}}
MARKET_TOOL = {"type": "function", "function": {
    "name": "market_status",
    "description": "NIFTY 50 and SENSEX levels, changes and quote time.",
    "parameters": {"type": "object", "properties": {}}}}
SUMMARY_TOOL = {"type": "function", "function": {
    "name": "portfolio_summary",
    "description": "Total value, day change and gain of all the companies the user holds, and any company with no "
                   "price. Use it for a question about the whole portfolio.",
    "parameters": {"type": "object", "properties": {}}}}
COMPANY = {"type": "string", "description": "company name or symbol, as the user said it"}
SET_HOLDING_TOOL = {"type": "function", "function": {
    "name": "set_holding",
    "description": "Propose that the user holds this many shares of a company, optionally in one demat account and at "
                   "an average buy price. Nothing is saved until the user says yes.",
    "parameters": {"type": "object", "properties": {
        "name": COMPANY,
        "account": {"type": "string", "description": "last four digits of the demat account, as the user said them"},
        "quantity": {"type": "number", "description": "total shares, as the user said them"},
        "buy_price": {"type": "number", "description": "average buy price, as the user said it"},
        "symbol": SYMBOL},
        "required": ["name"]}}}
SET_LEVELS_TOOL = {"type": "function", "function": {
    "name": "set_levels",
    "description": "Propose a buy level and/or a sell target for a company. Nothing is saved until the user says yes.",
    "parameters": {"type": "object", "properties": {
        "name": COMPANY,
        "buy": {"type": "number", "description": "buy level, as the user said it"},
        "sell": {"type": "number", "description": "sell target, as the user said it"},
        "symbol": SYMBOL},
        "required": ["name"]}}}
WATCH_TOOL = {"type": "function", "function": {
    "name": "watch",
    "description": "Propose a watch level a percent below a company's price now. It is stored, and Friday tells the user when it is crossed, while Friday and this PC are running.",
    "parameters": {"type": "object", "properties": {
        "name": COMPANY,
        "drop_percent": {"type": "number", "description": "fall in percent, as the user said it (default 10)"},
        "symbol": SYMBOL},
        "required": ["name"]}}}
UNWATCH_TOOL = {"type": "function", "function": {
    "name": "unwatch",
    "description": "Propose stopping the watch on a company.",
    "parameters": {"type": "object", "properties": {"name": COMPANY, "symbol": SYMBOL}, "required": ["name"]}}}
TOOLS_UNLOCKED = [STOCK_TOOL, MARKET_TOOL, SUMMARY_TOOL, SET_HOLDING_TOOL, SET_LEVELS_TOOL, WATCH_TOOL, UNWATCH_TOOL]


@dataclass
class Result:
    reply: str
    table: str
    confirm: Instrument | None
    choices: list = field(default_factory=list)
    ask: str = ""                # "" (none), "unlock" (ask to unlock private items), "sensex" (did you mean Sensex?)
                                 # or "account" (which demat account a holding change is for)
    changes: list = field(default_factory=list)   # the proposed changes of the turn, saved only after a yes
    word: str = ""               # ask "symbol": the word as the user said it, which may be a company's symbol


@dataclass
class _Shown:
    label: str
    quote: Quote
    rupee: bool = True
    reason: str = ""

    @property
    def usable(self):
        return self.quote.status in ("fresh", "closed") and self.quote.price is not None

    @property
    def clock(self):
        return self.quote.time.strftime("%H:%M") if self.quote.time else ""


def _say(pair, hindi_text):
    """The English or Devanagari form of a fixed string pair."""
    return pair[1] if hindi_text else pair[0]


def _tokens(text):
    return TOKEN.findall(text.lower())


def _base(item):
    return item.symbol.split(":", 1)[1]


def _is_bse(item):
    return item.symbol.startswith("BOM:")


def _label(item):
    """What is said and shown for a company: a BSE company is its name, never its numeric code."""
    return item.name if _is_bse(item) else _base(item)


def _choice(item):
    """A company as offered in a choice or a do-you-mean: the name, with the NSE symbol in brackets."""
    return item.name if _is_bse(item) else f"{item.name} ({_base(item)})"


def _company_hit(tokens, item):
    """The symbol (3+ characters) as a whole word, or the first distinctive word of the name (4+ letters)."""
    base = _base(item).lower()
    if len(base) >= 3 and base in tokens:
        return True
    words = [word for word in _tokens(item.name) if word not in STOP_WORDS]
    return bool(words) and len(words[0]) >= 4 and words[0] in tokens


def hindi_question(text):
    """True when the question is Hindi or Hinglish. False for 'in english' (hindi.ENGLISH_REQUEST)."""
    if hindi.ENGLISH_REQUEST.search(text or ""):
        return False
    if hindi.looks_hindi(text) or hindi_replies.wants(text):
        return True
    return any(word in HINDI_ROMAN for word in _tokens(text or ""))


def change_request(text):
    """True when the words ask to change holdings or levels (a sell target, a count of shares, an account, a watch, or
    a percent move with a level). Decided by the words alone, with no company list. A percent move that names the
    market or the index is not a change request."""
    lowered = text.lower()
    if CHANGE.search(lowered):
        return True
    return not INDEX_WORDS.search(lowered) and bool(PERCENT.search(lowered))


def private_question(text, level, known, listed):
    """True when answering the question needs private items: a change request, a confirmed company, a listed company
    with a price word (or a strong match), or a strong match that is not about the index. Decided by the words, before
    any model."""
    lowered = text.lower()
    tokens = _tokens(text)
    if change_request(text) or STRONG.search(lowered) or any(_company_hit(tokens, item) for item in known):
        return True
    words = [token for token in tokens if token not in ("nifty", "sensex", "market")]
    if any(_company_hit(words, item) for item in listed) and (PRICE_WORDS.search(lowered) or level == "strong"):
        return True
    return level == "strong" and not INDEX_WORDS.search(lowered)


def unlock_yes(text):
    """True when the words are a yes to the unlock question: the unlock request, or one of the yes sentences."""
    if private_items.phrase(text) == "unlock":
        return True
    cleaned = " ".join(re.sub(r"[^\w\u0900-\u097f\s]", "", str(text or "").lower()).split())
    return cleaned in UNLOCK_SENTENCES


def _sound(token):
    """A rough sound key: x as ks, c as s, then no vowels (sensex and sansex both give snsks)."""
    return re.sub(r"[aeiouy]", "", token.replace("x", "ks").replace("c", "s"))


def near_sensex(text, known):
    """True when a word (or two neighbouring words joined) sounds like Sensex, in a price question that names no
    confirmed company and does not say Sensex. Such a question is asked first (SENSEX_ASK), never guessed."""
    lowered = text.lower()
    if STRONG.search(lowered) or any(_company_hit(_tokens(text), item) for item in known):
        return False
    if "sensex" in lowered or "सेंसेक्स" in text or not PRICE_WORDS.search(lowered):
        return False
    tokens = _tokens(text)
    heard = [_sound(token) for token in tokens] + [_sound(a + b) for a, b in zip(tokens, tokens[1:])]
    return SENSEX_SOUND in heard


SYMBOL_ASK = ("By '{}', do you mean the company?", "क्या '{}' से आपका मतलब कंपनी है?")


def symbol_ask(word, hindi):
    """The question for a lone symbol. It names only the word as said: no company name, no quantity."""
    return SYMBOL_ASK[1 if hindi else 0].format(word)


def lone_symbol(text, known, recent):
    """(the word as said, the company) when the only portfolio signal in the sentence is a word that equals a confirmed
    company's symbol: no portfolio, price or index word, no change request, no company-name word, and no recent
    portfolio turn. Else None. Such a sentence is asked about first, never answered as a portfolio question."""
    if recent or change_request(text):
        return None
    lowered = text.lower()
    if STRONG.search(lowered) or PRICE_WORDS.search(lowered) or INDEX_WORDS.search(lowered):
        return None
    tokens = _tokens(text)
    for item in known:
        words = [word for word in _tokens(item.name) if word not in STOP_WORDS]
        if words and len(words[0]) >= 4 and words[0] in tokens:
            return None                          # a company-name word: the sentence is about that company
    for item in known:
        base = _base(item).lower()
        if len(base) >= 3 and base in tokens:
            said = re.search(rf"(?<![A-Za-z0-9]){re.escape(base)}(?![A-Za-z0-9])", text, re.IGNORECASE)
            return (said.group(0) if said else base), item
    return None


def match(text, known, listed, recent):
    """strong, weak or None. A portfolio turn under two minutes old (recent) makes any match at least strong."""
    lowered = text.lower()
    tokens = _tokens(text)
    if change_request(text) or STRONG.search(lowered) or any(_company_hit(tokens, item) for item in known):
        level = "strong"
    elif WEAK.search(lowered) or any(_company_hit(tokens, item) for item in listed):
        level = "weak"
    else:
        return None
    return "strong" if recent else level


def _scrubbed(text):
    """The clock times in the text, and the text without them or the index label (NIFTY 50 is not a price)."""
    text = text.translate(DEVANAGARI_DIGITS)
    times = CLOCK.findall(text)
    return times, INDEX_LABEL.sub(" ", CLOCK.sub(" ", text))


def _numbers(text):
    text = re.sub(r"(?<=\d),(?=\d)", "", text)
    return NUMBER.findall(text)


def check_reply(reply, facts, asked):
    """True when the model's reply may be said: not empty, no advice, and every number in it is in the facts (to the
    precision it is written with, so 2850 accepts 2850.40). The user's question (asked) is not a source of numbers
    and is not used."""
    if not reply or not reply.strip() or ADVICE.search(reply.lower()) or STATUS_WORD.search(reply.lower()):
        return False
    reply_times, reply_text = _scrubbed(reply)
    fact_times, fact_text = _scrubbed(facts)
    if any(clock not in fact_times for clock in reply_times):
        return False
    fact_values = [float(number) for number in _numbers(fact_text)]
    for number in _numbers(reply_text):
        decimals = len(number.split(".")[1]) if "." in number else 0
        tolerance = 0.5 * 10 ** -decimals + 1e-9
        if not any(abs(float(number) - value) <= tolerance for value in fact_values):
            return False
    return True


def _label_pattern(label):
    return re.compile(rf"(?<![a-z0-9]){re.escape(label.lower())}(?![a-z0-9])")


def check_reply_bound(reply, facts):
    """check_reply for several companies at once. facts maps each shown label to its fact line. The whole reply must
    pass check_reply against all the facts. Then each sentence with a number must name exactly one label and pass
    check_reply against that label's fact. With one fact, the name is not needed."""
    if not check_reply(reply, "\n".join(facts.values()), ""):
        return False
    if len(facts) < 2:
        return True
    for sentence in SENTENCE_END.split(reply):
        times, body = _scrubbed(sentence)
        if not times and not _numbers(body):
            continue
        named = [label for label in facts if _label_pattern(label).search(sentence.lower())]
        if len(named) != 1 or not check_reply(sentence, facts[named[0]], ""):
            return False
    return True


def _fact(shown):
    """What the model is told about one quote. A stale or unavailable quote carries no price. The data status is not
    written here: it is never said to the user (v0.2.74)."""
    if shown.usable:
        change = (f"change {shown.quote.change_pct:.2f} percent" if shown.quote.change_pct is not None
                  else "change unknown")
        closed = ", market closed" if shown.quote.status == "closed" else ""
        return f"{shown.label} price {shown.quote.price:.2f} {change} as of {shown.clock}{closed}"
    if shown.quote.status == "stale":
        return f"{shown.label} price not available: the last quote, at {shown.clock}, is too old"
    detail = f", {shown.reason}" if shown.reason else ""
    return f"{shown.label} unavailable{detail}"


def _notice(shown, hindi_text=False):
    reason = f" ({shown.reason})" if shown.reason else ""
    last = _say(LAST_QUOTE, hindi_text).format(clock=shown.clock) if shown.clock else ""
    return _say(UNAVAILABLE, hindi_text).format(label=shown.label, reason=reason, last=last)


def _price_line(shown):
    sign = "₹" if shown.rupee else ""
    change = ""
    if shown.quote.change_pct is not None:
        change = f" ({shown.quote.change_pct:+.2f}%)"
    return f"{shown.label}: {sign}{indian(shown.quote.price)}{change}, as of {shown.clock}."


def _table(shown_list):
    rows = ["Name | Price | Change | As of"]
    for shown in shown_list:
        if shown.usable:
            change = f"{shown.quote.change_pct:+.2f}%" if shown.quote.change_pct is not None else "-"
            rows.append(f"{shown.label} | {indian(shown.quote.price)} | {change} | {shown.clock}")
        else:
            rows.append(f"{shown.label} | unavailable | - | {shown.clock or '-'}")
    return "\n".join(rows)


def _plain(text):
    return Result(reply=text, table="", confirm=None, choices=[])


def _same_company(item, quote):
    """The sheet's name for the quote shares the company's first word. ETFs are not checked this way."""
    if item.etf:
        return True
    words = _tokens(item.name)
    return bool(words) and words[0] in _tokens(quote.name)


def checked_quote(item, quote):
    """The quote, or an unavailable quote when the sheet names another company. Returns (quote, reason)."""
    if quote is not None and not _same_company(item, quote):
        return Quote(quote.symbol, None, None, quote.name, quote.time, "unavailable"), \
            "the sheet's name doesn't match this company"
    return quote, ""


def _clean(spoken):
    """The spoken name without words that match almost every company (limited, india and so on)."""
    return " ".join(word for word in _tokens(spoken) if word not in STOP_WORDS)


def _symbol_of(text):
    """An exchange symbol as the code accepts it: NSE:<A-Z 0-9 & _ ->, BOM:<same>, or a bare symbol (NSE). Upper case.
    None for anything else (BSE:, spaces, a sentence)."""
    found = SYMBOL_FORM.fullmatch(str(text or "").strip().upper())
    return None if found is None else f"{found.group(1) or 'NSE'}:{found.group(2)}"


def _spoken_symbol(spoken):
    """The symbol the spoken words are, when the model gave none: six digits are a BSE code, one word is a symbol."""
    text = str(spoken or "").strip()
    digits = text.translate(DEVANAGARI_DIGITS)
    if re.fullmatch(r"[0-9]{6}", digits):
        return f"BOM:{digits}"
    return _symbol_of(text) if re.fullmatch(r"\S+", text) else None


def _held_total(item):
    """The quantity held of one company, over all accounts."""
    return sum((held.quantity for held in portfolio_store.holdings() if held.symbol == item.symbol), Decimal(0))


def _holding_item(holdings, symbol):
    """An instrument for a held company that is not confirmed (its name is the holding's company name)."""
    held = next(h for h in holdings if h.symbol == symbol)
    return Instrument(isin=held.isin, symbol=symbol, name=held.company)


class _Turn:
    def __init__(self, said="", hindi_text=False):
        self.said = said
        self.hindi = hindi_text
        self.shown = []
        self.facts = []
        self.details = []            # per shown: the level_text line of a company with a holding or a level, else None
        self.company = False
        self.changes = []
        self.summary_text = None     # the portfolio totals line(s), once the summary ran
        self.summary_table = ""

    def _add(self, shown, detail=None):
        self.shown.append(shown)
        self.facts.append(_fact(shown))
        self.details.append(detail)
        return self.facts[-1]

    def _not_found(self, spoken):
        return _plain(_say(NOT_FOUND, self.hindi).format(spoken=spoken))

    def _resolve(self, spoken, symbol="", changing=False):
        """(item, None) for a confirmed company. (None, Result) when the user must choose or confirm first, or when the
        company is not found. Confirmed companies come first: by the spoken name, and by the suggested symbol when it is
        one of them. Otherwise the suggested symbol (or the spoken words, when the model gave none) is looked up in the
        quote sheet: its name is asked back, and only a yes saves the company. The symbol is checked before the sheet
        sees it, and no price is read here."""
        name = _clean(spoken)
        known = portfolio_store.known()
        given = str(symbol or "").strip()
        suggested = _symbol_of(given) if given else None
        if given and suggested is None:
            return None, self._not_found(spoken)
        confirmed = instruments.match(name, known) if name else []
        for item in known:
            if suggested is not None and item.symbol == suggested and item not in confirmed:
                confirmed.append(item)
        if len(confirmed) == 1:
            return confirmed[0], None
        if len(confirmed) > 1:
            names = "; ".join(_choice(item) for item in confirmed)
            return None, Result(reply=_say(WHICH_ONE, self.hindi).format(names=names), table="", confirm=None,
                                choices=confirmed)
        candidate = suggested if given else _spoken_symbol(spoken)
        if candidate is None:
            return None, self._not_found(spoken)
        quote = quotes.get([candidate], portfolio_store.sheet_id()).get(candidate)
        sheet_name = (quote.name if quote is not None else "").strip()
        if not sheet_name or sheet_name.startswith("#"):          # empty, or a sheet error such as #N/A
            return None, self._not_found(spoken)
        item = Instrument(isin="", symbol=candidate, name=sheet_name)
        text = _say(DO_YOU_MEAN, self.hindi).format(label=_choice(item))
        return None, Result(reply=text, table="", confirm=item, choices=[])

    def stock(self, spoken, symbol=""):
        """The tool result for one company, or a Result when the user must choose first (before any price is read)."""
        item, outcome = self._resolve(spoken, symbol)
        if outcome is not None:
            return outcome
        return self._read(item)

    def _quote(self, item):
        """The checked quote of one company from the sheet (None when the sheet has none)."""
        table = quotes.get([item.symbol], portfolio_store.sheet_id())
        return checked_quote(item, table.get(item.symbol))[0]

    def _read(self, item):
        self.company = True
        table = quotes.get([item.symbol], portfolio_store.sheet_id())
        quote, mismatch = checked_quote(item, table.get(item.symbol))
        label = _label(item)
        if quote is None:
            shown = _Shown(label, Quote(item.symbol, None, None, "", None, "unavailable"), reason="no quote")
        elif mismatch:
            shown = _Shown(label, quote, reason=mismatch)
        else:
            shown = _Shown(label, quote)
        levels = portfolio_store.levels().get(item.symbol)
        quantity = _held_total(item)
        detail = None
        if quantity or levels is not None:
            detail = portfolio_report.level_text(label, quote, levels, quantity, self.hindi)
        return self._add(shown, detail)

    def change(self, name, args):
        """One change tool call: proposed and collected, never written. A Result ends the turn (a question, or a
        refusal in the user's language); otherwise the tool answer is returned to the model."""
        kind = CHANGE_TOOLS[name]
        item, outcome = self._resolve(str(args.get("name", "")), str(args.get("symbol", "")), changing=True)
        if outcome is not None:
            return outcome
        quote = self._quote(item) if kind == "watch" else None
        try:
            proposed = portfolio_change.propose(kind, item, args, said=self.said, quote=quote)
        except portfolio_change.Refused as refusal:
            return _plain(refusal.reply_hi if self.hindi else refusal.reply_en)
        if proposed not in self.changes:      # the model repeated the same call: one change, one line
            self.changes.append(proposed)
        return CHANGE_ANSWER

    def total(self):
        """The portfolio totals, read in one quotes call for every held company. The text is the reply; the model's
        words are not used. Returns the tool answer."""
        holdings = portfolio_store.holdings()
        if not holdings:
            self.summary_text = _say(NONE_HELD, self.hindi)
            return self.summary_text
        symbols = list(dict.fromkeys(held.symbol for held in holdings))
        table = quotes.get(symbols, portfolio_store.sheet_id())
        known = {item.symbol: item for item in portfolio_store.known()}
        checked = {}
        for symbol in symbols:
            item = known.get(symbol) or _holding_item(holdings, symbol)
            checked[symbol] = checked_quote(item, table.get(symbol))[0]
        levels = portfolio_store.levels()
        figures = portfolio_report.summary(holdings, checked, levels, synced=portfolio_store.synced_times())
        self.summary_text = portfolio_report.summary_text(figures, self.hindi)
        self.summary_table = portfolio_report.summary_table(holdings, checked, levels)
        return self.summary_text

    def market(self):
        table = quotes.get([quotes.SENSEX], portfolio_store.sheet_id())
        lines = []
        for symbol, label in INDEX_LABELS.items():
            quote = table.get(symbol) or Quote(symbol, None, None, "", None, "unavailable")
            lines.append(self._add(_Shown(label, quote, rupee=False)))
        return "\n".join(lines)

    def result(self, content, asked):
        if self.summary_text is not None or any(detail is not None for detail in self.details):
            # A portfolio figure is in the reply: only code-written sentences are said, never the model's words.
            lines = [self.summary_text] if self.summary_text is not None else []
            for shown, detail in zip(self.shown, self.details):
                if detail is not None:
                    lines.append(detail)
                elif not shown.usable:
                    lines.append(_notice(shown, self.hindi))
                else:
                    lines.append(_price_line(shown))
            table = self.summary_table or _table(self.shown)
            return Result(reply="\n".join(lines), table=table, confirm=None, choices=[])
        facts = "\n".join(self.facts)
        if len(self.shown) >= 2:
            body_ok = check_reply_bound(content, {shown.label: fact for shown, fact in zip(self.shown, self.facts)})
        else:
            body_ok = check_reply(content, facts, asked)
        lines = []
        for shown in self.shown:
            if not shown.usable:
                lines.append(_notice(shown, self.hindi))
            elif not body_ok:
                lines.append(_price_line(shown))
            elif shown.clock not in content:
                lines.append(f"{shown.label}, as of {shown.clock}.")
        parts = [content.strip()] if body_ok and content.strip() else []
        return Result(reply="\n".join(parts + lines), table=_table(self.shown), confirm=None, choices=[])


def _system(hinglish):
    language = "Reply in Hinglish, in Roman script." if hinglish else "Reply in English."
    return ("You are Friday's portfolio helper. Answer only from the tool results. Use stock_status for a company "
            "the user named, market_status for the market, portfolio_summary for the whole portfolio. For a change, "
            "call set_holding, set_levels, watch or unwatch with the numbers the user said; the user confirms. Never "
            "give a price, change, time, total or other number that the tool results do not give. Never advise to "
            "buy, sell or hold, and never predict. Never mention data status labels or how the data was fetched. "
            + language)


def _why(error):
    if isinstance(error, (google_auth.GoogleError, portfolio_store.StoreError)):
        return str(error)
    return "Friday couldn't read its quote data."


def _known_or_none():
    """The confirmed companies for routing while locked; an unreadable store counts as none (never raised here)."""
    try:
        return portfolio_store.known()
    except portfolio_store.StoreError:
        return []


def _unlock_result(hinglish):
    return Result(reply=UNLOCK_ASK[1 if hinglish else 0], table="", confirm=None, choices=[], ask="unlock")


def sensex(_=None):
    """The SENSEX line only, read after a yes to "did you mean Sensex?". No model is asked."""
    try:
        turn = _Turn()
        turn.market()
        turn.shown = [shown for shown in turn.shown if shown.label == "SENSEX"]
        turn.facts = [_fact(shown) for shown in turn.shown]
        turn.details = [None for _ in turn.shown]
        return turn.result("", "")
    except Exception as error:      # the same plain line as run()
        return _plain(f"Quotes are unavailable right now: {_why(error)}")


def run(text, level, model, hinglish, unlocked):
    """One portfolio turn. Returns a Result, or None for a weak match the model did not answer with a tool."""
    try:
        return _run(text, level, model, hinglish, unlocked)
    except local_chat.LocalError:
        raise
    except Exception as error:      # the sheet, the store or the list: said plainly, never raised
        return _plain(_say(UNAVAILABLE_NOW, hinglish).format(why=_why(error)))


def _run(text, level, model, hinglish, unlocked):
    # Locked: a question that needs private items is asked first, whatever the model would do (the code's own check)
    if not unlocked and private_question(text, level, _known_or_none(), []):
        return _unlock_result(hinglish)
    if not local_chat.supports_tools(model):
        return _plain(_say(NOT_READY, hinglish)) if level == "strong" else None
    tools = TOOLS_UNLOCKED if unlocked else [MARKET_TOOL, private_items.UNLOCK_TOOL]
    messages = [{"role": "system", "content": _system(hinglish)}, {"role": "user", "content": text}]
    turn = _Turn(said=text, hindi_text=hinglish)
    content = ""
    for _ in range(MAX_ROUNDS):
        body = {"model": model, "messages": messages, "stream": False, "tools": tools,
                "chat_template_kwargs": {"enable_thinking": False}}
        with hearing.generating(model):
            reply = llama.reply(local_chat.request("/v1/chat/completions", body, timeout=local_chat.TIMEOUT_SECONDS))
        content, calls = reply["content"], reply["tool_calls"]
        if not calls:
            break
        messages.append(llama.assistant_message(content, calls))
        for call in calls:
            name, args = call["function"]["name"], call["function"]["arguments"]
            if name == private_items.UNLOCK_TOOL["function"]["name"] and not unlocked:
                return _unlock_result(hinglish)     # the model asked for the unlock: the code's words, never its own
            if name == "stock_status" and unlocked:
                outcome = turn.stock(str(args.get("name", "")), str(args.get("symbol", "")))
                if isinstance(outcome, Result):
                    return outcome
                answer = outcome
            elif name == "portfolio_summary" and unlocked:
                answer = turn.total()
            elif name in CHANGE_TOOLS and unlocked:
                outcome = turn.change(name, args)
                if isinstance(outcome, Result):
                    return outcome
                answer = outcome
            elif name == "market_status":
                answer = turn.market()
            else:
                answer = "That tool is not available."
            messages.append(llama.tool_message(call["id"], name, answer))
    else:
        content = ""        # the model still wanted tools after the last round: nothing it wrote is used
    if turn.changes:
        if any(change.kind == "holding" and change.quantity is not None and not change.account
               for change in turn.changes):
            return Result(reply=_say(ACCOUNT_ASK, hinglish), table="", confirm=None, choices=[],
                          ask="account", changes=turn.changes)
        return Result(reply=portfolio_change.readback(turn.changes, hinglish), table="", confirm=None, choices=[],
                      changes=turn.changes)
    if PORTFOLIO.search(text.lower()) and turn.summary_text is None:
        turn.total()        # a question about the portfolio always gets the totals, whatever the model called
    if turn.summary_text is None and not turn.shown:
        if level == "weak":
            return None
        return _plain(_say(ASK_NAME, hinglish))
    return turn.result(content, text)
