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
import instruments
import llama
import local_chat
import portfolio_store
import quotes
from instruments import Instrument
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

UNLOCK = "Unlock Friday to hear stock or portfolio details."
NOT_READY = "The local model is not ready, so I can't answer that yet."
HOLDINGS = "Holdings aren't set up yet. I can read prices for companies you confirm."
ASK_NAME = "I couldn't read a price from that. Say the company name again."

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


def match(text, known, listed, recent):
    """strong, weak or None. A portfolio turn under two minutes old (recent) makes any match at least strong."""
    lowered = text.lower()
    tokens = _tokens(text)
    if STRONG.search(lowered) or any(_company_hit(tokens, item) for item in known):
        level = "strong"
    elif WEAK.search(lowered) or any(_company_hit(tokens, item) for item in listed):
        level = "weak"
    else:
        return None
    return "strong" if recent else level


def indian(value):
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
    if not reply or not reply.strip() or ADVICE.search(reply.lower()):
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


def _fact(shown):
    """What the model is told about one quote. A stale or unavailable quote carries no price."""
    if shown.usable:
        change = (f"change {shown.quote.change_pct:.2f} percent" if shown.quote.change_pct is not None
                  else "change unknown")
        return f"{shown.label} price {shown.quote.price:.2f} {change} as of {shown.clock} status {shown.quote.status}"
    if shown.quote.status == "stale":
        return f"{shown.label} status stale, last quote {shown.clock}, no price given"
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
            + language)


def _why(error):
    if isinstance(error, (google_auth.GoogleError, portfolio_store.StoreError)):
        return str(error)
    return "Friday couldn't read its quote data."


def run(text, level, model, hinglish, unlocked):
    """One portfolio turn. Returns a Result, or None for a weak match the model did not answer with a tool."""
    try:
        return _run(text, level, model, hinglish, unlocked)
    except local_chat.LocalError:
        raise
    except Exception as error:      # the sheet, the store or the list: said plainly, never raised
        return _plain(f"Quotes are unavailable right now: {_why(error)}")


def _run(text, level, model, hinglish, unlocked):
    if not unlocked and level == "strong":
        return _plain(UNLOCK)
    if not local_chat.supports_tools(model):
        return _plain(NOT_READY) if level == "strong" else None
    tools = [STOCK_TOOL, MARKET_TOOL] if unlocked else [MARKET_TOOL]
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
