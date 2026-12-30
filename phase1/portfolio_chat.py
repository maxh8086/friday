"""Portfolio questions, answered by the local model with two read-only tools, and checked before they are said.

- match() routes a turn: strong (portfolio words or a confirmed company), weak (market words or a listed company),
  or None.
- run() answers one turn. The model sees only the tool results (quote facts). Every price, change and time in the
  reply is written by this code, except that a model reply is used when each of its numbers is in the facts and it
  gives no advice. Otherwise the reply is built here.
- Errors from the sheet, the store or the securities list become a plain "unavailable" line. local_chat.LocalError
  propagates: the server answers it.
- Nothing here sends data anywhere but the local model (local_chat.request); there is no web search.
"""

import re
from dataclasses import dataclass, field

import google_auth
import hearing
import hindi
import hindi_replies
import instruments
import llama
import local_chat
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

UNLOCK_ASK = ("That needs private items, which are locked. Unlock now?",
              "यह private जानकारी अभी बंद है। Unlock करूँ?")
SENSEX_ASK = ("Did you mean Sensex?", "क्या आपका मतलब Sensex था?")
NOT_READY = "The local model is not ready, so I can't answer that yet."
HOLDINGS = "Holdings aren't set up yet. I can read prices for companies you confirm."
ASK_NAME = "I couldn't read a price from that. Say the company name again."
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
    r"|(?<![a-z0-9])account\s+\d{4}(?!\d)"
    r"|(?<![a-z0-9])\d+(?:\.\d+)?\s*(?:pe|par|पर)\s+(?:aa\s*jaaye|aa\s*jaye|aa\s*jay|aa\s*jae|aaye|aye|आए|आ\s*जाए)"
    r"(?![a-z])")
PERCENT = re.compile(
    r"\d+(?:\.\d+)?\s*(?:%|percent|per\s*cent)\s*(?:\S+\s+)?(?:niche|neeche|below|down|गिर|नीचे)"
    r"|(?:niche|neeche|below|down|गिर|नीचे)\s+(?:\S+\s+)?\d+(?:\.\d+)?\s*(?:%|percent|per\s*cent)")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")
STATUS_WORD = re.compile(r"\b(?:fresh|stale)\b|\bstatus\s+(?:fresh|stale|closed|unavailable)\b")

STOCK_TOOL = {"type": "function", "function": {
    "name": "stock_status",
    "description": "Last price, change and quote time of one company the user named.",
    "parameters": {"type": "object", "properties": {
        "name": {"type": "string", "description": "company name or symbol, as the user said it"}},
        "required": ["name"]}}}
MARKET_TOOL = {"type": "function", "function": {
    "name": "market_status",
    "description": "NIFTY 50 and SENSEX levels, changes and quote time.",
    "parameters": {"type": "object", "properties": {}}}}


@dataclass
class Result:
    reply: str
    table: str
    confirm: Instrument | None
    choices: list = field(default_factory=list)
    ask: str = ""                # "" (none), "unlock" (ask to unlock private items) or "sensex" (did you mean Sensex?)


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


def _tokens(text):
    return TOKEN.findall(text.lower())


def _base(item):
    return item.symbol.split(":", 1)[1]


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


def _notice(shown):
    reason = f" ({shown.reason})" if shown.reason else ""
    last = f" Last quote {shown.clock}." if shown.clock else ""
    return f"{shown.label}: unavailable{reason}.{last}"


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


def _name_words(text):
    return [word for word in _tokens(text) if word not in STOP_WORDS]


def _clean(spoken):
    """The spoken name without words that match almost every company (limited, india and so on)."""
    return " ".join(word for word in _tokens(spoken) if word not in STOP_WORDS)


class _Turn:
    def __init__(self):
        self.shown = []
        self.facts = []
        self.company = False

    def _add(self, shown):
        self.shown.append(shown)
        self.facts.append(_fact(shown))
        return self.facts[-1]

    def stock(self, spoken):
        """The tool result for one company, or a Result when the user must choose first (before any price is read)."""
        name = _clean(spoken)
        known = portfolio_store.known()
        hits = instruments.match(name, known) if name else []
        if len(hits) == 1:
            return self._read(hits[0])
        listed = instruments.listed()
        hits = instruments.match(name, listed) if name else []
        if len(hits) > 1:
            exact = [item for item in listed if _name_words(item.name) == name.split()]
            if len(exact) == 1:
                hits = exact
        if not hits:
            return _plain(f"{spoken} isn't on the securities list, so its price is unavailable.")
        if len(hits) > 1:
            names = "; ".join(f"{item.name} ({_base(item)})" for item in hits)
            return Result(reply=f"Which one do you mean: {names}?", table="", confirm=None, choices=hits)
        item = hits[0]
        if item.symbol not in {company.symbol for company in known}:
            return Result(reply=f"Do you mean {item.name} ({_base(item)})? Say yes to add it to your companies.",
                          table="", confirm=item, choices=[])
        return self._read(item)

    def _read(self, item):
        self.company = True
        table = quotes.get([item.symbol], portfolio_store.sheet_id())
        quote = table.get(item.symbol)
        label = _base(item)
        if quote is None:
            return self._add(_Shown(label, Quote(item.symbol, None, None, "", None, "unavailable"),
                                    reason="no quote"))
        if not _same_company(item, quote):
            quote = Quote(quote.symbol, None, None, quote.name, quote.time, "unavailable")
            return self._add(_Shown(label, quote, reason="the sheet's name doesn't match this company"))
        return self._add(_Shown(label, quote))

    def market(self):
        table = quotes.get([quotes.SENSEX], portfolio_store.sheet_id())
        lines = []
        for symbol, label in INDEX_LABELS.items():
            quote = table.get(symbol) or Quote(symbol, None, None, "", None, "unavailable")
            lines.append(self._add(_Shown(label, quote, rupee=False)))
        return "\n".join(lines)

    def result(self, content, asked):
        facts = "\n".join(self.facts)
        if len(self.shown) >= 2:
            body_ok = check_reply_bound(content, {shown.label: fact for shown, fact in zip(self.shown, self.facts)})
        else:
            body_ok = check_reply(content, facts, asked)
        lines = []
        for shown in self.shown:
            if not shown.usable:
                lines.append(_notice(shown))
            elif not body_ok:
                lines.append(_price_line(shown))
            elif shown.clock not in content:
                lines.append(f"{shown.label}, as of {shown.clock}.")
        parts = [content.strip()] if body_ok and content.strip() else []
        return Result(reply="\n".join(parts + lines), table=_table(self.shown), confirm=None, choices=[])


def _system(hinglish):
    language = "Reply in Hinglish, in Roman script." if hinglish else "Reply in English."
    return ("You are Friday's read-only quote helper. Answer only from the tool results. Use stock_status for a "
            "company the user named and market_status for the market. Never give a price, change, time or other "
            "number that the tool results do not give. Never advise to buy, sell or hold, and never predict. "
            "Never mention data status labels or how the data was fetched. " + language)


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
        return _plain(f"Quotes are unavailable right now: {_why(error)}")


def _run(text, level, model, hinglish, unlocked):
    # Locked: a question that needs private items is asked first, whatever the model would do (the code's own check)
    if not unlocked and private_question(text, level, _known_or_none(), instruments.cached()):
        return _unlock_result(hinglish)
    if not local_chat.supports_tools(model):
        return _plain(NOT_READY) if level == "strong" else None
    tools = [STOCK_TOOL, MARKET_TOOL] if unlocked else [MARKET_TOOL, private_items.UNLOCK_TOOL]
    messages = [{"role": "system", "content": _system(hinglish)}, {"role": "user", "content": text}]
    turn = _Turn()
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
                outcome = turn.stock(str(args.get("name", "")))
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
    if not turn.shown:
        if level == "weak":
            return None
        return _plain(HOLDINGS if PORTFOLIO.search(text.lower()) else ASK_NAME)
    result = turn.result(content, text)
    if PORTFOLIO.search(text.lower()) and not turn.company:
        result.reply = f"{HOLDINGS} {result.reply}".rstrip()
    return result
