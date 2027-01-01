"""
Which broker read a sentence asks for (plan item P.6). server.py asks this only when the sentence has an account word.

pick(text) asks Gemma, the model llama-server already has loaded, with one tool. It gets the sentence and nothing
else: no history, no memory and no broker data, before or after. The reply only chooses a topic and a broker from
fixed lists; the read and the answer are made by code. The same pattern as intent.py, kept apart from it so that
picker's choices are not changed.

pick returns an Ask, None (not a broker question) or "skipped" (too long, model not loaded, server error). It never
raises.
"""

import re
from dataclasses import dataclass

import intent
import llama
import settings

TIMEOUT = 3
MAX_TOKENS = 60
MAX_NAME = 60

BROKER_WORDS = {"upstox": ("upstox", "अपस्टॉक्स", "अपस्टोक्स"), "zerodha": ("zerodha", "ज़ेरोधा", "जेरोधा")}
_LATIN = re.compile(
    r"(?<![a-z])(upstox|zerodha|funds?|margins?|balance|paisa|paise|positions?|orders?|trades?|mutual funds?|"
    r"sips?|ipos?|gtt|alerts?|profile)(?![a-z])")
_DEVANAGARI = ("अपस्टॉक्स", "अपस्टोक्स", "ज़ेरोधा", "जेरोधा", "फंड", "फ़ंड", "मार्जिन", "बैलेंस", "पैसा", "पैसे",
               "पोजीशन", "पोज़ीशन", "पोजिशन", "ऑर्डर", "आर्डर", "ट्रेड", "म्यूचुअल", "एसआईपी", "आईपीओ", "जीटीटी",
               "अलर्ट", "प्रोफाइल", "प्रोफ़ाइल")

# An order to change something, whatever the model says: it begins with the verb ("delete my GTT"), or gives it as a
# command ("cancel karo", "हटा दो"). "was my order cancelled" is a question and does not match.
_CHANGE = re.compile(
    r"^(please )?(buy|sell|delete|remove|cancel|place|modify)(?![a-z])|"
    r"(?<![a-z])(delete|remove|cancel|modify) (karo|kar do|kar de)(?![a-z])|"
    r"हटाओ|हटा दो|कैंसल करो|कैंसल कर दो|डिलीट करो|डिलीट कर दो")
_MTF = re.compile(r"(?<![a-z])(mtf|margin fund(ed|ing)?)(?![a-z])|एमटीएफ")

TOPICS = ("funds", "positions", "mtf", "orders", "trades", "mf_holdings", "mf_orders", "sips", "ipos", "ipo",
          "ipo_applications", "gtt", "alerts", "profile", "change")
# the brokers that have each topic
HAS = {topic: ("upstox", "zerodha") for topic in ("funds", "positions", "orders", "trades", "mf_holdings", "profile")}
HAS.update({topic: ("upstox",) for topic in ("mtf", "mf_orders", "sips", "ipos", "ipo", "ipo_applications")})
HAS.update({topic: ("zerodha",) for topic in ("gtt", "alerts")})

TOOL = {"type": "function", "function": {
    "name": "read_broker",
    "description": "Read something from the user's stock broker account, or say that they ask to change something.",
    "parameters": {"type": "object", "properties": {
        "topic": {"type": "string", "enum": list(TOPICS), "description": (
            "funds: money or margin available. positions: open positions and their profit or loss. mtf: only "
            "when they say MTF or margin funded positions. orders: today's orders, their status, whether one went through. trades: today's executed trades. "
            "mf_holdings: mutual funds held. mf_orders: mutual fund orders. sips: SIPs. ipos: which IPOs are open or "
            "upcoming. ipo: one named IPO's dates, price or lot. ipo_applications: the user's own IPO applications. "
            "gtt: GTT trigger orders. alerts: price alerts at the broker. profile: account profile. change: the user "
            "asks to buy, sell, place, change, cancel, delete or remove something (an order, GTT or alert), or to move money.")},
        "broker": {"type": "string", "enum": ["upstox", "zerodha", "any"]},
        "name": {"type": "string", "description": "the IPO's name in English letters, only for topic ipo"}},
        "required": ["topic"]}}}

SYSTEM = (
    "You route questions about the user's stock broker accounts (Upstox, Zerodha). The user may speak English, Hindi "
    "or Hinglish. If the sentence asks about their broker account or about IPOs, or asks to change something in the "
    "account, call read_broker. Anything else, including orders of food or goods, medicines, reminders, mail and "
    "general questions about markets or words, gets no tool: reply with the word NONE.")


@dataclass(frozen=True)
class Ask:
    topic: str
    broker: str               # "upstox", "zerodha" or "any" (no broker said)
    name: str = ""            # an IPO's name, for topic "ipo"


def has_account_word(text):
    lowered = str(text or "").lower()
    return bool(_LATIN.search(lowered)) or any(word in lowered for word in _DEVANAGARI)


def named_broker(text):
    """The one broker the sentence names, else None."""
    lowered = str(text or "").lower()
    found = [key for key, names in BROKER_WORDS.items() if any(name in lowered for name in names)]
    return found[0] if len(found) == 1 else None


def names_broker(text):
    lowered = str(text or "").lower()
    return any(name in lowered for names in BROKER_WORDS.values() for name in names)


def pick(text):
    try:
        return _pick(text)
    except Exception:
        return "skipped"


def _pick(text):
    if not text or len(text) > intent.MAX_CHARS or not intent.model_ready():
        return "skipped"
    body = {
        "model": settings.DEFAULT_LOCAL_MODEL,
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}],
        "tools": [TOOL],
        "temperature": 0,
        "max_tokens": MAX_TOKENS,
        "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    lowered = " ".join(text.lower().split())
    calls = llama.reply(llama.call("/v1/chat/completions", body, timeout=TIMEOUT)).get("tool_calls") or []
    if not calls:
        return None
    function = calls[0].get("function") or {}
    args = function.get("arguments") if isinstance(function.get("arguments"), dict) else {}
    topic = args.get("topic")
    if function.get("name") != "read_broker" or topic not in TOPICS:
        return None
    if _CHANGE.search(lowered):
        topic = "change"
    elif topic == "mtf" and not _MTF.search(lowered):
        topic = "funds"
    if topic == "alerts" and named_broker(text) != "zerodha":   # "alerts" alone are Friday's own price alerts
        return None
    name = args.get("name") if isinstance(args.get("name"), str) else ""
    name = " ".join("".join(ch if ch.isprintable() else " " for ch in name).split())[:MAX_NAME]
    return Ask(topic, named_broker(text) or "any", name)


def brokers_for(ask, signed_in):
    """The broker keys to read, or "say which" (none named, none signed in), or "lacks" (the named one has no such
    thing)."""
    have = HAS[ask.topic]
    if ask.broker != "any":
        return [ask.broker] if ask.broker in have else "lacks"
    if len(have) == 1:
        return list(have)
    live = [key for key in have if key in signed_in]
    return live or "say which"
