"""
The list of things the user can save from the recent talk, and the checks that come before saving.

Pure: no model, no database, no log. Items are numbered by the caller; this module only picks them.

- recent_items: web answers (a web search or research reply, kept as whole sentences with its addresses) and
  things the user said (kept as said). The model's own answers are not offered. Private and action turns are
  left out. Only the last few exchanges are listed, newest first.
- web_note: a reply as a short note: whole sentences, no source list, no addresses, no markdown, up to 400 characters.
- confidential: the level ("refuse", "private" or "") and the reason, by pattern, in English, Hindi and Hinglish.
- asks_to_save / bare_phrase: the words that ask for a save.
- last_is_private: whether the newest exchange has a private or action turn.
"""

import re
from dataclasses import dataclass

NOTE_CHARS = 400
ENGINES_NOT_SAID = ("instant", "research")

_SOURCES = re.compile(r"(?:^|\s)[*#]*\s*sources?\s*:\s*(?=\n|$|https?://|www\.|[\w-]+\.[a-z]{2,})",
                      re.IGNORECASE | re.MULTILINE)
_MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_URL = re.compile(r"https?://[^\s)\]>]+|www\.[^\s)\]>]+", re.IGNORECASE)
_ADDRESS = _URL    # a real address only (http, https, www); a bare name such as ASP.NET is kept
_MD_MARKS = re.compile(r"[*`#]+")
_BULLET = re.compile(r"^\s*(?:[-•]|\d+[.)])\s+", re.MULTILINE)
_SENTENCE_END = re.compile(r"(?<=[.!?।])\s+")
_SAVE_WORDS = re.compile(r"\b(?:remember|save|note)\b|\byaad\b", re.IGNORECASE)
_SAVE_HINDI = ("याद", "सेव")
_PUNCT = re.compile(r"[.,!?;:\"'।()]")
_BARE = {"remember that", "remember this", "इसे याद रखो", "इसको याद रखो", "याद रखो इसे",
         "yaad rakho ise", "ise yaad rakho", "isse yaad rakho"}
_YES_NO = {"yes", "no", "yeah", "yep", "nope", "ok", "okay", "sure", "haan", "han", "ha", "ji", "nahi", "nahin",
           "nah", "हाँ", "हां", "नहीं", "नही", "जी"}


@dataclass(frozen=True)
class Item:
    kind: str                  # "web" or "said"
    text: str
    urls: tuple = ()


# ---- turns -------------------------------------------------------------------------------------------

def _role(turn):
    return turn.get("role") if isinstance(turn, dict) else None


def _hidden(turn):
    return bool(turn.get("private") or turn.get("action"))


def _is_web(turn):
    return bool(turn.get("searched")) or turn.get("engine") == "research"


def _norm(text):
    return " ".join(_PUNCT.sub("", str(text).lower()).split())


def _urls(turn):
    sources = [url.strip() for url in (turn.get("sources") or []) if isinstance(url, str) and url.strip()]
    if not sources:
        sources = [m.rstrip(".,;:!?") for m in _URL.findall(turn.get("text") or "")]
    return tuple(dict.fromkeys(sources))


def _spans(turns):
    """[start, end) of each exchange: a user turn and the turns up to the next user turn."""
    starts = [i for i, t in enumerate(turns) if _role(t) == "user"]
    return [(s, starts[k + 1] if k + 1 < len(starts) else len(turns)) for k, s in enumerate(starts)]


def _said_ok(turn, reply):
    """A user turn is a said item when it is information, not a question, a save request or a command."""
    text = str(turn.get("text") or "").strip()
    if not text or text.endswith(("?", "？")) or asks_to_save(text) or bare_phrase(text):
        return False
    if _norm(text) in _YES_NO:
        return False
    if reply is not None and (reply.get("searched") or reply.get("engine") in ENGINES_NOT_SAID):
        return False
    return True


def recent_items(turns, limit=6):
    """Saveable items from the last `limit` exchanges, newest first. Pure: the turns are not changed."""
    if limit <= 0 or not turns:
        return []
    items = []
    for start, end in reversed(_spans(turns)[-limit:]):
        reply = next((t for t in turns[start + 1:end] if _role(t) == "assistant"), None)
        for turn in reversed(turns[start:end]):
            if not isinstance(turn, dict) or _hidden(turn):
                continue
            if _role(turn) == "assistant" and _is_web(turn):
                note = web_note(turn.get("text") or "")
                if note:
                    items.append(Item("web", note, _urls(turn)))
            elif _role(turn) == "user" and _said_ok(turn, reply):
                items.append(Item("said", str(turn["text"]).strip(), ()))
    return items


def last_is_private(turns):
    """True when the newest exchange has a turn marked private or action."""
    turns = [t for t in (turns or []) if isinstance(t, dict)]
    last_user = max((i for i, t in enumerate(turns) if _role(t) == "user"), default=0)
    return any(_hidden(t) for t in turns[last_user:])


# ---- web notes ---------------------------------------------------------------------------------------

def web_note(reply):
    """A web reply as whole sentences, up to 400 characters, with no source list, address or markdown."""
    text = str(reply or "")
    m = _SOURCES.search(text)
    if m:
        text = text[:m.start()]
    text = _MD_LINK.sub(r"\1", text)
    text = _MD_MARKS.sub("", text)
    text = _BULLET.sub("", text)
    text = " ".join(text.split())
    # A sentence that names an address is dropped whole: its meaning is in the address, not in the words.
    sentences = [s for s in _SENTENCE_END.split(text) if s.strip() and not _ADDRESS.search(s)]
    if not sentences:
        return ""
    kept = []
    for sentence in sentences:
        candidate = " ".join(kept + [sentence])
        if len(candidate) > NOTE_CHARS:
            break
        kept.append(sentence)
    if kept:
        return " ".join(kept)
    cut = sentences[0][:NOTE_CHARS - 1]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:") + "…"


# ---- confidential ------------------------------------------------------------------------------------

_REFUSE = [
    (re.compile(r"(?:\bpassword\b|\bpasswd\b|\bpasscode\b|पासवर्ड)\s*(?:is|was|hai|है|:|=)\s*\S+", re.IGNORECASE),
     "a password"),
    (re.compile(r"(?:\bpin\b|पिन)\s*(?:code\s*)?(?:is|was|hai|hain|number|no\.?|code|:|=|है)\s*\d{4,6}\b",
                re.IGNORECASE), "a PIN"),
    (re.compile(r"\b(?:atm|debit card|card)\s+pin\b\s*\d{4,6}\b", re.IGNORECASE), "a PIN"),
    (re.compile(r"(?:\bpin\b|पिन)\s+\d{4,6}\s+(?:hai|hain|है)(?=\s|$)", re.IGNORECASE), "a PIN"),
    (re.compile(r"(?:\botp\b|ओटीपी|\bone[- ]time (?:password|code|pin)\b)\D{0,15}\d{4,8}\b", re.IGNORECASE),
     "a one-time code"),
    (re.compile(r"\b(?:cvv|cvc|cvv2)\b\D{0,15}\d{3,4}\b", re.IGNORECASE), "a card number"),
    (re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)"), "a card number"),
    (re.compile(r"\b(?:bank account|account number|account no\.?|a/c)\b\D{0,20}\d{6,18}\b", re.IGNORECASE),
     "a bank account number"),
    (re.compile(r"(?:\baadhaar\b|\baadhar\b|\badhaar\b|आधार)\D{0,20}\d{4}\s?\d{4}\s?\d{4}\b", re.IGNORECASE),
     "an Aadhaar number"),
    (re.compile(r"(?<!\d)\d{4} \d{4} \d{4}(?!\d)"), "an Aadhaar number"),
    (re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), "a PAN"),
    (re.compile(r"(?:\bpassport\b|पासपोर्ट)\D{0,20}[A-Za-z]\d{7}\b", re.IGNORECASE), "a passport number"),
]

_PRIVATE = [
    (re.compile(r"\b(?:diabetes|cancer|asthma|covid|diagnos(?:is|ed)|surgery|hospital|medicine|prescription|"
                r"fever|bukhar|bukhaar|sick|illness|disease|tabiyat|bimari|dawai|doctor)\b|"
                r"\bmy (?:health|blood (?:pressure|sugar)|report)\b|"
                r"बीमारी|बीमार|दवा|डॉक्टर|अस्पताल|बुखार|स्वास्थ्य", re.IGNORECASE), "health"),
    (re.compile(r"\b(?:salary|income|bonus|loan|emi|bank balance|credit score|net worth|debt|tankhwah|tankhaah|"
                r"vetan|kamai)\b|सैलरी|वेतन|तनख्वाह|कर्ज|लोन|बोनस|कमाई", re.IGNORECASE), "money"),
    (re.compile(r"\b(?:phone|mobile|cell|whatsapp)\b\D{0,20}\d{6,}|(?:फोन|मोबाइल)\D{0,20}\d{6,}|"
                r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)", re.IGNORECASE), "a phone number"),
    (re.compile(r"\b(?:i live at|my (?:home |house |flat )?address|home address|mera address|mera pata|"
                r"mera ghar|my address)\b|मेरा (?:पता|घर|एड्रेस)", re.IGNORECASE), "a home address"),
    (re.compile(r"\b(?:date of birth|birth ?date|dob|born on|mera birthday|my birthday)\b|"
                r"जन्म\s?(?:तिथि|तारीख|दिन)", re.IGNORECASE), "a date of birth"),
]


# An Indian PIN code (6 digits) is a postal code: not a PIN. Only the user's own is private (a home address).
_POSTAL_PIN = re.compile(r"\bpin\s?code\b\s*(?:is|was|hai|hain|:|=|है)?\s*\d{6}(?!\d)", re.IGNORECASE)
_OWN_POSTAL_PIN = re.compile(r"\b(?:my|mera|meri|mere)\s+pin\s?code\b", re.IGNORECASE)


def confidential(text):
    """("refuse" | "private" | "", reason). Refuse wins over private. Pattern check only."""
    text = str(text or "")
    checked = _POSTAL_PIN.sub(" ", text)
    for pattern, reason in _REFUSE:
        if pattern.search(checked):
            return "refuse", reason
    for pattern, reason in _PRIVATE:
        if pattern.search(checked):
            return "private", reason
    if _POSTAL_PIN.search(text) and _OWN_POSTAL_PIN.search(text):
        return "private", "a home address"
    return "", ""


# ---- save words --------------------------------------------------------------------------------------

def asks_to_save(text):
    """Whole words remember, save, note; याद, yaad, सेव."""
    text = str(text or "")
    return bool(_SAVE_WORDS.search(text)) or any(word in text for word in _SAVE_HINDI)


_ORDER = re.compile(r"^\s*(?:please\s+|friday[,]?\s+)?(?:save\b|note\b|remember\b(?!\s+to\b))", re.IGNORECASE)
_ORDER_WORDS = ("सेव करो", "save karo", "yaad rakho")


def order_to_save(text):
    """A request that is clearly an order to save: it starts (after please or Friday) with save, note or remember
    (not "remember to"), or it has सेव करो, save karo or yaad rakho. "how do I save money?" is a question, not an order."""
    text = " ".join(str(text or "").split())
    return bool(_ORDER.match(text)) or any(word in text for word in _ORDER_WORDS)


def bare_phrase(text):
    """A bare "remember that" (or Hindi or Hinglish) with nothing else: it names no fact."""
    return _norm(text) in _BARE
