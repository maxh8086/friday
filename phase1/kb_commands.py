"""
The memory's spoken commands: "remember ...", "forget ... about ...", "what do you know about ...", and the two
follow-ups "how do you know that" and "that's wrong, ...". The app answers them itself, before any model.

Facts are the user's own words (kb_store). A model only turns one sentence into a fact (kb_ontology.extract).
Nothing is said as saved, changed or forgotten until the database has confirmed it. No user words go to a log.
"""

import logging
import re
import time
from datetime import datetime

import hearing
import kb_ontology
import kb_search
import kb_store
import local_chat
import save_items
import private_items   # the gate for private facts (mail and calendar): open 5 minutes after a Windows Hello check
import websearch
from kb_store import KBError

log = logging.getLogger("kb_commands")

PENDING_SECONDS = 120       # the forget question waits this long for a yes or no
RECENT_SECONDS = 120        # "how do you know" and "that's wrong" apply to a fact mentioned this recently
MAX_FORGET = 5              # more facts than this: read three and ask for more detail
ASK_LIMIT = 5               # facts read out for "what do you know about ..."
SEARCH_LIMIT = 10           # word search results looked at for a forget request
FILLER = frozenset(("it", "this", "that", "everything"))     # "forget it" is not a topic
ME = frozenset(("me", "मेरे", "mere", "मेरी"))
# Words that name nobody: "forget about my email" is not a request about a sender called "my".
NOBODY = ME | frozenset(("my", "the", "your", "a", "an", "all", "meri"))
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
HINDI = re.compile("[\u0900-\u097f]")
SAVE_ANSWERS = ("yes", "no", "private", "open")       # answers to an open save question
_SAVE_PRIVATE = frozenset(("private", "निजी", "save it as private"))
_SAVE_OPEN = frozenset(("not confidential", "normal"))
_PUNCT = re.compile(r"[.,!?;:\"'।()]")

# Replies: (English, Devanagari). The Devanagari one is used when the request contains Devanagari.
KEPT = ("Kept.", "ठीक है, रखा है।")
FORGOTTEN = ("Forgotten.", "भूल गई।")
UNDERSTOOD = ("I didn't understand that. Please say it again.", "यह मैं समझ नहीं पाई। कृपया फिर से कहो।")
NOTHING_RECENT = ("I have nothing recent to change.", "इस बारे में अभी कुछ नहीं है।")
NOTHING_TO_SAVE = ("I have nothing recent to save. Say what I should remember.",
                   "सेव करने लायक कोई नई बात नहीं है। बताओ क्या याद रखूँ।")
NOT_SAVED = ("Not saved.", "ठीक है, सेव नहीं किया।")
FROM_PRIVATE = ("I can't save that from mail, calendar or portfolio.",
                 "मेल, कैलेंडर या पोर्टफ़ोलियो से मैं यह सेव नहीं कर सकती।")
NOTHING_TO_EXPLAIN = ("I have nothing recent to explain.", "इस बारे में अभी कुछ नहीं है।")
SORRY = ("I couldn't do that.", "यह मैं नहीं कर पाई।")
WHOLE = ('Say the whole correct sentence, for example "that\'s wrong, Priya is helping me with SVM".',
         'पूरा सही वाक्य कहो, जैसे "गलत है, प्रिया SVM में मेरी मदद कर रही है"।')
MIN_WHOLE_WORDS = 4         # a shorter correction ("it's Priya") would mean nothing when read back later
ASK_BACK = frozenset(("what did you want to ask me", "what did you want to ask", "tum mujhse kya puchna chahti thi",
                      "kya puchna tha", "तुम मुझसे क्या पूछना चाहती थी", "क्या पूछना था"))
NOTHING_TO_ASK = ("I have nothing to ask you.", "मेरे पास अभी तुमसे पूछने के लिए कुछ नहीं है।")
# A secondary PC (a copy from a sync folder): memory is read-only, so nothing is changed and nothing is asked yes or no.
READ_ONLY_TEXT = "This PC has a copy. Make it primary in Settings to change it."
READ_ONLY_TEXT_HI = "इस PC में एक कॉपी है। बदलने के लिए Settings में इसे primary बनाओ।"
READ_ONLY = (READ_ONLY_TEXT, READ_ONLY_TEXT_HI)
ADDED = ("Added.", "जोड़ दिया।")
NOT_ADDED = ("Okay, I won't add it.", "ठीक है, नहीं जोड़ूँगी।")
SAME_PERSON = ("Done.", "हो गया।")
SEPARATE = ("Okay, they stay separate.", "ठीक है, अलग रखूँगी।")
LOCKED_ASK = ("Private items are locked, so I can't say what I want to ask.",
              "निजी जानकारी बंद है, इसलिए नहीं बता सकती कि क्या पूछना है।")
LOCKED_PERSON = ("Private items are locked, so I didn't do that.", "निजी जानकारी बंद है, इसलिए मैंने वह नहीं किया।")
HABIT_YES = ("Done. A preview starts now: nothing moves for 7 days.",
             "हो गया। अभी से पूर्वावलोकन शुरू होता है: 7 दिन तक कुछ नहीं हटेगा।")
HABIT_NO = ("Okay, I won't ask again.", "ठीक है, फिर नहीं पूछूँगी।")
PAUSED_YES = ("Okay, the rule is on again. A new preview starts: nothing moves for 7 days.",
              "ठीक है, नियम फिर चालू है। नया पूर्वावलोकन शुरू होता है: 7 दिन तक कुछ नहीं हटेगा।")
PAUSED_NO = ("Okay, the rule stays off.", "ठीक है, नियम बंद रहेगा।")
PRIVATE_ASKS = ("person", "habit", "paused")     # asked and answered only while the private items gate is open
SUGGEST_HINT = (' I have a question for you. Say "what did you want to ask me".',
                ' मेरा तुमसे एक सवाल है। "तुम मुझसे क्या पूछना चाहती थी" कहो।')
HINT_DAY = "suggestion_hint_day"      # meta: the day the question hint was last added to a save reply
MODEL_DOWN = {
    "save": ("I couldn't save that: the local model isn't available.",
             "यह सेव नहीं हो पाया: लोकल मॉडल उपलब्ध नहीं है।"),
    "change": ("I couldn't change that: the local model isn't available.",
               "यह बदल नहीं पाई: लोकल मॉडल उपलब्ध नहीं है।"),
}
DB_DOWN = {
    "save": ("I couldn't save that: the memory can't be opened.", "यह सेव नहीं हो पाया: मेमोरी नहीं खुल रही।"),
    "change": ("I couldn't change that: the memory can't be opened.", "यह बदल नहीं पाई: मेमोरी नहीं खुल रही।"),
    "forget": ("I couldn't forget that: the memory can't be opened.", "यह भूल नहीं पाई: मेमोरी नहीं खुल रही।"),
    "look": ("I couldn't look that up: the memory can't be opened.", "मेमोरी नहीं खुल रही, इसलिए देख नहीं पाई।"),
}

# ---------------------------------------------------------------------------
# The phrases. Each is tried on the text with a leading "please" or "Friday," removed and the end punctuation
# taken off; a trailing "?" is kept as a flag, because "what do you know about ...?" is a question.
# ---------------------------------------------------------------------------
_LEAD = re.compile(r"^(?:(?:please|pls|friday)\b[\s,]*)+", re.IGNORECASE)

_REMEMBER = [
    re.compile(r"^remember\s+(?!to\b|me\b|when\b)(?:that\s+)?(?P<x>.+)$", re.IGNORECASE),
    re.compile(r"^याद रखो(?:\s+कि)?\s+(?P<x>.+)$"),
    re.compile(r"^याद रखना\s+कि\s+(?P<x>.+)$"),
    re.compile(r"^yaad rakho(?:\s+ki)?\s+(?P<x>.+)$", re.IGNORECASE),
    re.compile(r"^yaad rakhna\s+ki\s+(?P<x>.+)$", re.IGNORECASE),
    re.compile(r"^(?P<x>.+?),\s*(?:याद रखना|yaad rakhna)$", re.IGNORECASE),
]
_FORGET = [
    re.compile(r"^forget\s+(?:(?:that|what i said)\s+)?about\s+(?P<x>.+)$", re.IGNORECASE),
    re.compile(r"^forget\s+that\s+(?P<x>.+)$", re.IGNORECASE),
    re.compile(r"^(?P<x>.+?)\s+(?:के\s+)?बारे में भूल जाओ$"),
    re.compile(r"^भूल जाओ\s+(?P<x>.+?)\s+के बारे में$"),
    re.compile(r"^(?P<x>.+?)\s+ke\s+baa?re\s+mein\s+bhool\s+jao$", re.IGNORECASE),
]
_MAIL_FROM = re.compile(r"^mail from\s+", re.IGNORECASE)
_MAIL_WORD = re.compile(r"\s+(?:mails?|emails?|मेल|ईमेल)$", re.IGNORECASE)
_ASK = [
    re.compile(r"^what do you know about\s+(?P<x>.+)$", re.IGNORECASE),
    re.compile(r"^(?P<x>.+?)\s+(?:के\s+)?बारे में क्या\s+(?:जानती हो|पता है)$"),
    re.compile(r"^(?P<x>.+?)\s+ke\s+baa?re\s+mein\s+kya\s+(?:pata\s+hai|jaanti\s+ho)$", re.IGNORECASE),
]
_WHY = [
    re.compile(r"^how do you know that$", re.IGNORECASE),
    re.compile(r"^why do you think that$", re.IGNORECASE),
    re.compile(r"^यह तुम्हें कैसे पता(?: है)?$"),
    re.compile(r"^tumhe kaise pata(?: hai)?$", re.IGNORECASE),
]
_CORRECT = [
    re.compile(r"^(?:that'?s|that is) wrong,?\s+(?P<x>.+)$", re.IGNORECASE),
    re.compile(r"^no,?\s+actually,?\s+(?P<x>.+)$", re.IGNORECASE),
    re.compile(r"^गलत है,?\s+(?P<x>.+)$"),
    re.compile(r"^galat hai,?\s+(?P<x>.+)$", re.IGNORECASE),
]


def _body(text):
    """The request without a leading please or Friday, the apostrophes straightened, and the end punctuation
    taken off. Returns (body, question)."""
    body = " ".join(str(text or "").replace("\u2019", "'").split())
    body = _LEAD.sub("", body).strip()
    question = body.endswith("?")
    return body.rstrip(" ?.!"), question


def _hit(patterns, body):
    for pattern in patterns:
        found = pattern.match(body)
        if found and found.group("x").strip():
            return found.group("x").strip()
    return None


def _save_answer(body):
    """"yes", "no", "private" or "open" for a reply to a save question, or None."""
    key = " ".join(_PUNCT.sub("", body.casefold()).split())
    if key in _SAVE_PRIVATE:
        return "private"
    if key in _SAVE_OPEN:
        return "open"
    kind = websearch.answer_kind(body)
    return kind if kind in ("yes", "no") else None


def match(text, pending=False, recent=False, save=False):
    """(command, argument) for a memory request, or None. Pure: no state, no model, no database.
    yes and no only count while a question is pending; save: a save question is open, so private and
    not confidential also answer it. why and correct only count when recent. A bare "remember that" is no command."""
    body, question = _body(text)
    if not body or save_items.bare_phrase(body):
        return None
    if save:
        kind = _save_answer(body)
        if kind is not None:
            return (kind, None)
    if pending:
        kind = websearch.answer_kind(body)
        if kind is not None:
            return (kind, None)
    if body.casefold().rstrip("।").strip() in ASK_BACK:
        return ("suggestions", None)
    if not question:
        said = _hit(_REMEMBER, body)
        if said:
            return ("remember", said)
    about = _hit(_FORGET, body)
    if about and about.casefold() not in FILLER:
        return ("forget", about)
    about = _hit(_ASK, body)
    if about:
        return ("ask", about)
    if recent:
        if any(pattern.match(body) for pattern in _WHY):
            return ("why", None)
        new = _hit(_CORRECT, body)
        if new:
            return ("correct", new)
    return None


# ---------------------------------------------------------------------------
# Read back and save: the wording (the sentences are copied by code, never by a model)
# ---------------------------------------------------------------------------
def _join(*parts):
    return " ".join(part for part in parts if part)


def _refusal(reason, hi):
    if hi:
        return f"यह मैं सेव नहीं कर सकती: इसमें {reason} है, और मेरी मेमोरी फ़ाइल encrypted नहीं है।"
    return f"I can't save that: it contains {reason}, and my memory file is not encrypted."


def _when(moment, hi):
    when = datetime.fromtimestamp(moment)
    return f"{when.day}/{when.month}" if hi else f"{when.day} {MONTHS[when.month - 1]}"


def _addresses(fact_id):
    """The full addresses a web fact was saved with, one per line in the store; no empty ones."""
    return [line.strip() for line in kb_store.source_ref(fact_id).splitlines() if line.strip()]


def _source(item, hi):
    """(the source line of the read-back, the source line of a confidential read-back). Own words have no address."""
    if item.kind != "web":
        return (_pick(hi, ("You said it.", "यह आपने कहा था।")), "")
    sites = kb_store.site_names(item.urls) if item.urls else ""
    if not sites:
        line = _pick(hi, ("I don't have the page address.", "पेज का पता मेरे पास नहीं है।"))
    else:
        line = f"स्रोत: {sites}।" if hi else f"Source: {sites}."
    return (line, line)


def _question(allowed, hi):
    """The read-back of the allowed items, with the yes or no question. allowed: (Item, level, reason)."""
    if len(allowed) == 1:
        item, level, reason = allowed[0]
        normal, confidential = _source(item, hi)
        if level == "private":
            if hi:
                return _join(f"यह निजी लग रहा है ({reason})।", item.text, confidential,
                             "private, not confidential, या नहीं कहो।")
            return _join(f"This looks confidential ({reason}).", item.text, confidential,
                         "Say private, not confidential, or no.")
        if hi:
            return _join("यह सेव करूँ?", item.text, normal, "हाँ या नहीं कहो।")
        return _join("Save this?", item.text, normal, "Say yes or no.")
    confidential_any = any(level == "private" for _, level, _ in allowed)
    parts = []
    for item, level, reason in allowed:
        normal, confidential = _source(item, hi)
        if level == "private":
            note = f"यह निजी लग रहा है ({reason})।" if hi else f"This looks confidential ({reason})."
            parts.append(_join(item.text, confidential, note))
        else:
            parts.append(_join(item.text, normal))
    count = len(allowed)
    if hi:
        tail = "private, not confidential, या नहीं कहो।" if confidential_any else "हाँ या नहीं कहो।"
        return _join(f"ये {count} सेव करूँ?", *parts, tail)
    tail = "Say private, not confidential, or no." if confidential_any else "Say yes or no."
    return _join(f"Save these {count}?", *parts, tail)


def _read_out(fact, hi):
    """A fact as the read-out gives it: a web fact starts with its sites and the day it was saved."""
    if fact.source_kind != "web":
        return _sentence(fact.note)
    sites = kb_store.site_names(_addresses(fact.id))
    when = _when(fact.created_at, hi)
    if hi:
        head = f"{sites} से, {when} को सेव किया: " if sites else f"वेब से (पेज का पता नहीं), {when} को सेव किया: "
    else:
        head = f"From {sites}, saved on {when}: " if sites else f"From the web (page not known), saved on {when}: "
    return head + _sentence(fact.note)


# ---------------------------------------------------------------------------
# The state machine
# ---------------------------------------------------------------------------
def _plain(note):
    return " ".join(str(note or "").split()).rstrip(".!?")


def _sentence(note):
    return _plain(note) + "."


def _pick(hi, pair):
    return pair[1] if hi else pair[0]


def _habit_question(item, hi):
    """"You have deleted 19 of 20 mails from X. ..." (trash) or "archived" (archive): the counts are the habit's."""
    name, seen, matched = item["name"], item["seen"], item["matched"]
    if hi:
        verb = "हटाए" if item["action"] == "trash" else "आर्काइव किए"
        return f"आपने {name} से {seen} में से {matched} मेल {verb} हैं। उन्हें अपने-आप साफ़ करूँ? हाँ या नहीं कहो।"
    verb = "deleted" if item["action"] == "trash" else "archived"
    return f"You have {verb} {matched} of {seen} mails from {name}. Clean them up automatically? Say yes or no."


def _paused_question(item, hi):
    """A restored mail's rule: the category is named for promotions and social mail (an any rule keeps the plain words)."""
    category, name = item.get("category"), item["name"]
    if hi:
        if category in ("promotions", "social"):
            kind = "प्रचार वाला मेल" if category == "promotions" else "सोशल मेल"
            return f"आपने मेरे नियम से हटाया गया {name} का {kind} वापस लिया। नियम रखूँ? हाँ या नहीं कहो।"
        return f"आपने मेरे नियम से हटाया गया एक मेल वापस लिया, {name} से। नियम रखूँ? हाँ या नहीं कहो।"
    if category in ("promotions", "social"):
        return f"You restored {category} mail my rule moved, from {name}. Keep the rule? Say yes or no."
    return f"You restored a mail my rule moved, from {name}. Keep the rule? Say yes or no."


def question_for(item):
    """The English question for one item from next_suggestion (the HUD panel asks in English)."""
    return _suggestion_question(item, hi=False)


def _suggestion_question(item, hi):
    """The yes or no question for one item from kb_store.next_suggestion."""
    if item["kind"] == "habit":
        return _habit_question(item, hi)
    if item["kind"] == "paused":
        return _paused_question(item, hi)
    if item["kind"] == "person":
        if hi:
            return (f'क्या {item["calendar_name"]} ({item["address"]}) और {item["existing_name"]} '
                    "एक ही व्यक्ति हैं? हाँ या नहीं कहो।")
        return (f'Is {item["calendar_name"]} ({item["address"]}) the same person as '
                f'{item["existing_name"]}? Say yes or no.')
    description = _plain(item["description"])
    if item["kind"] == "link":
        if hi:
            return f'क्या मैं एक नया लिंक जोड़ूँ, "{item["name"]}": {description}? हाँ या नहीं कहो।'
        return f'Should I add a new link, "{item["name"]}": {description}? Say yes or no.'
    if hi:
        return f'क्या मैं एक नई तरह की चीज़ जोड़ूँ, "{item["name"]}": {description}? हाँ या नहीं कहो।'
    return f'Should I add a new kind of thing, "{item["name"]}": {description}? Say yes or no.'


def _mail_name(who):
    """"mail from Acme Deals" and "Acme Deals mails" both name Acme Deals; any other words are kept as they are."""
    name = _MAIL_WORD.sub("", _MAIL_FROM.sub("", who.strip(), count=1)).strip()
    return who if not name or _nobody(name) else name


def _nobody(name):
    return all(word in NOBODY for word in name.casefold().split())


class Memory:
    """One per Friday. ask_model is like local_chat.request; model() returns the model name; now() the time."""

    def __init__(self, ask_model, model, now=time.time, gate=None):
        self._ask = ask_model
        self._model = model
        self._now = now
        self._gate = gate                    # the private items gate (private_items.GATE unless a test gives one)
        self.last_private = False            # the last answer showed a private fact: the server stores it private
        self.last_browsed = False            # the last answer showed a fact learned from Chrome searches: stored browsed
        self._hidden = False                 # the last answer left private facts out: the locked note is added
        self._pending = None     # (fact ids, time) while a forget question waits for yes or no
        self._last = None        # (fact id, time) of the fact last mentioned: remember, ask with one, why, correct
        self._save_pending = None   # (items, time) while a save question waits: items are (Item, level)
        self._suggest_pending = None   # (item, time) while "what did you want to ask me" waits for yes or no
        self.last_secret = False    # the turn refused a secret or showed or saved a confidential one

    # --- state ----------------------------------------------------------------
    def clear(self):
        """Drop the pending question and the last-mentioned fact (the conversation was closed or switched)."""
        self._pending = None
        self._last = None
        self._save_pending = None
        self._suggest_pending = None

    def drop_pending(self):
        """A request that is not a memory command came in: an open forget or save question no longer applies."""
        self._pending = None
        self._save_pending = None
        self._suggest_pending = None

    def _pending_now(self):
        if self._pending is not None and self._now() - self._pending[1] <= PENDING_SECONDS:
            return self._pending
        return None

    def _suggest_now(self):
        if self._suggest_pending is not None and self._now() - self._suggest_pending[1] <= PENDING_SECONDS:
            return self._suggest_pending
        return None

    def _waiting(self):
        """True while a forget question or a "what did you want to ask me" question waits for yes or no."""
        return self._pending_now() is not None or self._suggest_now() is not None

    def _save_now(self):
        if self._save_pending is not None and self._now() - self._save_pending[1] <= PENDING_SECONDS:
            return self._save_pending
        return None

    def _recent_now(self):
        if self._last is not None and self._now() - self._last[1] <= RECENT_SECONDS:
            return self._last
        return None

    def answers(self, text):
        """True when text is the yes or no that an open forget question is waiting for."""
        found = match(text, pending=self._waiting(), save=self._save_now() is not None)
        return found is not None and found[0] in SAVE_ANSWERS

    def matches(self, text):
        """True when handle would answer this text. No side effects."""
        return match(text, pending=self._waiting(), recent=self._recent_now() is not None,
                     save=self._save_now() is not None) is not None

    def _mention(self, fact_id):
        self._last = (fact_id, self._now())

    # --- entry point ------------------------------------------------------------
    def handle(self, text):
        """The reply for a memory request, or None when the text is not one (the caller carries on).
        A private fact is shown only while the gate is open; a closed gate asks Windows Hello first (when a private
        fact would be shown) and the reply says what was left out."""
        self.last_private = False
        self.last_secret = False
        self.last_browsed = False
        self._hidden = False
        reply = self._handle(text)
        if reply is not None and self._hidden:
            reply += private_items.locked_note(bool(HINDI.search(str(text or ""))))
        return reply

    def _private_open(self):
        """True when private facts may be shown: the gate is open, or the Hello check just verified."""
        gate = self._gate or private_items.GATE
        return gate.unlocked() or gate.unlock(private_items.PROMPT) == "verified"

    def _gated(self, facts):
        """The facts to show: private ones only when the gate is open (or the check verifies). Marks what it did."""
        if any(fact.source_kind == "browsing" for fact in facts):   # a topic learned from Chrome searches: never web-searched
            self.last_browsed = True
        if not any(fact.private for fact in facts):
            return facts
        if self._private_open():
            self.last_private = True
            return facts
        self._hidden = True
        return [fact for fact in facts if not fact.private]

    def _handle(self, text):
        hi = bool(HINDI.search(str(text or "")))
        pending = self._pending_now()
        saving = self._save_now()
        self._save_pending = None            # any request ends an open save question, unless it answers it
        if saving is not None:
            answer = match(text, save=True)
            if answer is not None and answer[0] in SAVE_ANSWERS:
                if kb_store.read_only():     # a copy: nothing is filed, and no question was ever asked
                    return _pick(hi, READ_ONLY)
                try:
                    return self._answer_save(answer[0], saving, hi)
                except KBError:
                    return _pick(hi, DB_DOWN["save"])
                except Exception as error:
                    log.warning("Save answer failed (%s)", type(error).__name__)
                    return _pick(hi, SORRY)
        suggest = self._suggest_now()
        found = match(text, pending=pending is not None or suggest is not None,
                      recent=self._recent_now() is not None)
        if found is None:
            self._pending = None
            self._suggest_pending = None
            return None
        command, argument = found
        if kb_store.read_only() and (command in ("remember", "forget", "correct", "yes")
                                     or (command == "no" and suggest is not None)):
            self._pending = None
            self._suggest_pending = None
            return _pick(hi, READ_ONLY)
        try:
            if command in ("yes", "no") and suggest is not None:
                self._pending = None
                self._suggest_pending = None
                return self._answer_suggestion(suggest[0], command == "yes", hi)
            if command == "yes":
                self._pending = None
                self._suggest_pending = None
                return self._forget_now(pending, hi)
            if command == "no":
                self._pending = None
                self._suggest_pending = None
                return _pick(hi, KEPT)
            self._pending = None
            self._suggest_pending = None
            if command == "remember":
                return self._remember(argument, hi)
            if command == "forget":
                return self._forget_ask(argument, hi)
            if command == "ask":
                return self._ask_about(argument, hi)
            if command == "why":
                return self._why(hi)
            if command == "suggestions":
                return self._ask_suggestion(hi)
            return self._correct(argument, hi)
        except KBError:
            return _pick(hi, DB_DOWN["look"])
        except Exception as error:               # a memory problem never becomes a traceback in the chat
            log.warning("Memory command failed (%s)", type(error).__name__)
            return _pick(hi, SORRY)

    # --- the model turns one sentence into one fact ---------------------------------
    def _extract(self, sentence, hi, action):
        """(fact, None) or (None, reply). The model is only asked for the one fact; nothing is written here.
        The accepted types and links are offered to the model; a memory that cannot be read offers none."""
        try:
            grown = kb_store.grown()
        except KBError:
            grown = None
        try:
            model = self._model()
            with hearing.generating(model):
                fact = kb_ontology.extract(sentence, model, self._ask, grown=grown)
        except local_chat.LocalError:
            return None, _pick(hi, MODEL_DOWN[action])
        if fact is None:
            return None, _pick(hi, UNDERSTOOD)
        return fact, None

    def _suggest(self, fact):
        """Stores the new type or link Gemma suggested, as suggested. Called only after the fact itself was saved as
        an open fact of the user's own words. A link's types are the subject's and the object's. A name the memory
        already knows (in any status, or close in meaning) is not stored again. Never raises: nothing it does
        changes the reply."""
        try:
            suggestion = fact.get("suggestion")
            if not suggestion:
                return
            if suggestion["kind"] == "link":
                names = list(kb_ontology.LINKS) + kb_store.defined_names("link")
                from_types, to_types = (fact["subject"]["type"],), (fact["object"]["type"],)
            else:
                names = list(kb_ontology.TYPES) + kb_store.defined_names("type")
                from_types, to_types = (), ()
            if kb_search.existing_name(suggestion["name"], suggestion["description"], names) is not None:
                return
            kb_store.suggest(suggestion, from_types, to_types)
        except Exception as error:
            log.warning("Suggestion not stored (%s)", type(error).__name__)

    # --- commands -------------------------------------------------------------------
    def _remember(self, said, hi):
        level, reason = save_items.confidential(said)
        if level == "refuse":                # a secret is never filed, and never sent to a model
            self.last_secret = True
            return _refusal(reason, hi)
        if level == "private":               # a confidential sentence is read back and asked about first
            return self.propose([save_items.Item("said", said.strip(), ())], hi)
        fact, error = self._extract(said, hi, "save")
        if error is not None:
            return error
        try:
            saved = kb_store.remember(fact, said, now=self._now())
        except KBError:
            return _pick(hi, DB_DOWN["save"])
        if not saved.private:                # open facts of the user's own words only
            self._suggest(fact)
        self._mention(saved.id)
        reply = f"सेव किया: {_sentence(said)}" if hi else f"Saved: {_sentence(said)}"
        return reply + self._hint(hi)

    def _hint(self, hi):
        """Once a day, after a save, when a question waits: the words that bring it. Never changes the save reply."""
        try:
            today = datetime.fromtimestamp(self._now()).strftime("%Y-%m-%d")
            if kb_store.meta_get(HINT_DAY) == today or kb_store.next_suggestion() is None:
                return ""
            kb_store.meta_set(HINT_DAY, today)
            return _pick(hi, SUGGEST_HINT)
        except Exception as error:
            log.warning("Question hint not added (%s)", type(error).__name__)
            return ""

    # --- what Friday asks (M7): one question at a time, a yes or no within 120 seconds ----------
    def _ask_suggestion(self, hi):
        """The next new type or link, or the same-person question. A same-person question is private: it is shown only
        while the gate is open (or the check verifies)."""
        if kb_store.read_only():             # a copy asks no yes or no question
            return _pick(hi, READ_ONLY)
        item = kb_store.next_suggestion()
        if item is None:
            return _pick(hi, NOTHING_TO_ASK)
        if item["kind"] in PRIVATE_ASKS:
            if not self._private_open():
                self._hidden = True
                return _pick(hi, LOCKED_ASK)
            self.last_private = True
        self._suggest_pending = (item, self._now())
        return _suggestion_question(item, hi)

    def _answer_suggestion(self, item, yes, hi):
        """A yes or no to a question from _ask_suggestion. Only "Done." or "Added." once the database has confirmed it."""
        if item["kind"] in PRIVATE_ASKS:
            if not self._private_open():
                self._hidden = True
                return _pick(hi, LOCKED_PERSON)
            self.last_private = True
            kb_store.answer_suggestion(item, yes)
            if item["kind"] == "person":
                return _pick(hi, SAME_PERSON if yes else SEPARATE)
            if item["kind"] == "habit":
                return _pick(hi, HABIT_YES if yes else HABIT_NO)
            return _pick(hi, PAUSED_YES if yes else PAUSED_NO)
        kb_store.answer_suggestion(item, yes)
        return _pick(hi, ADDED if yes else NOT_ADDED)

    # --- read back and save (the items come from save_items.recent_items) -------------------
    def save_request(self, text, items, chosen, private_last, hindi, failure=""):
        """The reply to a save request: a bare "remember that" or a request to save from the recent talk. items: the
        numbered list (save_items.recent_items); chosen: the 1-based numbers the model picked (valid only); private_last:
        the newest exchange was private; failure: the words to say when the model failed and nothing is picked.
        Nothing is filed here: this reads the items back, and a yes files them (propose, _answer_save)."""
        self.last_secret = False
        self.last_private = False
        bare = save_items.bare_phrase(text)
        if private_last and bare:              # "that" means the private turn, even when older items exist
            return _pick(hindi, FROM_PRIVATE)
        if not items:
            if private_last:
                return _pick(hindi, FROM_PRIVATE)
            return self.propose([], hindi)
        if not chosen and not bare and failure:
            return failure
        picked = [items[number - 1] for number in chosen] if chosen else [items[0]] if bare else []
        return self.propose(picked, hindi)

    def propose(self, items, hindi):
        """Reads back the items and opens the yes or no question. Refused items are named first and never filed.
        Nothing is filed here: a yes files each item through kb_ontology (_extract), in _answer_save."""
        self.last_secret = False
        self._pending = None
        self._save_pending = None
        self._suggest_pending = None
        if kb_store.read_only():             # a copy: no item is read back, no yes or no is asked
            return _pick(hindi, READ_ONLY)
        items = list(items or [])
        if not items:
            return _pick(hindi, NOTHING_TO_SAVE)
        refused, allowed = [], []
        for item in items:
            level, reason = save_items.confidential(item.text)
            if level == "refuse":
                refused.append(reason)
            else:
                allowed.append((item, level, reason))
        refusal = " ".join(_refusal(reason, hindi) for reason in refused)
        if refused:
            self.last_secret = True
        if not allowed:
            return refusal
        if any(level == "private" for _, level, _ in allowed):
            self.last_secret = True          # a confidential item is shown in the question
        self._save_pending = ([(item, level) for item, level, _ in allowed], self._now())
        question = _question(allowed, hindi)
        return _join(refusal, question)

    def _answer_save(self, kind, saving, hi):
        """yes, private or not confidential files each item through the model (kb_ontology.extract, _extract)
        and then the database. no saves nothing. "Saved under ..." only once the database has confirmed it."""
        items, _ = saving
        if kind == "no":
            return _pick(hi, NOT_SAVED)
        subjects, errors, last = [], [], None
        for item, level in items:
            private = kind == "private" or (kind == "yes" and level == "private")
            fact, error = self._extract(item.text, hi, "save")
            if error is not None:
                errors.append(error)           # this item is not filed; the others still are
                continue
            if item.kind == "web":
                saved = kb_store.remember(fact, item.text, "web", list(item.urls), private=private, now=self._now())
            else:
                saved = kb_store.remember(fact, item.text, private=private, now=self._now())
            if private:
                self.last_secret = True
            if item.kind != "web" and not saved.private:   # own words, saved open: may suggest a type or link
                self._suggest(fact)
            last = saved
            if saved.subject not in subjects:
                subjects.append(saved.subject)
        if last is not None:
            self._mention(last.id)
        parts = []
        if subjects:
            names = ", ".join(subjects)
            parts.append(f"{names} में सेव कर लिया।" if hi else f"Saved under {names}.")
        parts += list(dict.fromkeys(errors))[:1]
        return " ".join(parts)

    def _facts_for(self, who):
        """The current facts about who (a name, or me), newest first. Word search when no named thing has any."""
        if who.casefold() in ME:
            return self._gated(kb_store.you_facts())
        facts = []
        for thing in kb_store.find_things(who):
            facts += kb_store.facts_about(thing)
        if not facts:
            facts = kb_store.search(who, limit=SEARCH_LIMIT)
        seen, unique = set(), []
        for fact in facts:
            if fact.id not in seen:
                seen.add(fact.id)
                unique.append(fact)
        return self._gated(unique)

    def _nothing_about(self, who, hi):
        if not hi and who.casefold() in ME:
            return "I have nothing saved about you."
        return _pick(hi, (f"I have nothing saved about {who}.", f"{who} के बारे में कुछ सेव नहीं है।"))

    def _forget_ask(self, who, hi):
        name = _mail_name(who)
        facts = self._facts_for(name)
        senders = [] if _nobody(name) else [s for s in kb_store.senders_matching(name) if s["mails"]]
        if not facts and not senders:
            return self._nothing_about(who, hi)
        if len(facts) > MAX_FORGET:
            top = " ".join(_sentence(f.note) for f in facts[:3])
            if hi:
                return (f"{who} के बारे में {len(facts)} बातें सेव हैं। ये तीन हैं: {top} "
                        "कुछ और साफ़ बताओ।")
            return (f"I have {len(facts)} things saved about {who}. Here are three: {top} "
                    "Please be more specific.")
        mails = sum(s["mails"] for s in senders)
        self._pending = ([f.id for f in facts], self._now(), [s["id"] for s in senders])
        words = " ".join(_read_out(f, hi) for f in facts)
        if senders:
            many = len(senders) > 1          # say how many senders one word covers, before the yes
            if hi:
                source = f"{name} वाले {len(senders)} भेजने वालों" if many else name
                head = f"{source} से आए मेल की गिनती भूल जाऊँ? ({mails} मेल)"
                return f"{head} {'और ये भी: ' + words + ' ' if words else ''}हाँ या नहीं कहो।"
            source = f"{len(senders)} senders matching {name}" if many else name
            head = (f"Forget what I counted about mail from {source} "
                    f"({mails} mail{'' if mails == 1 else 's'})?")
            return f"{head} {'Also forget: ' + words + ' ' if words else ''}Say yes or no."
        if hi:
            head = "यह भूल जाऊँ?" if len(facts) == 1 else f"ये {len(facts)} भूल जाऊँ?"
            return f"{head} {words} हाँ या नहीं कहो।"
        head = "Forget this?" if len(facts) == 1 else f"Forget all {len(facts)}?"
        return f"{head} {words} Say yes or no."

    def _forget_now(self, pending, hi):
        """Removes what was asked about. "Forgotten." only once the database has confirmed both removals."""
        fact_ids, _, sender_ids = pending
        try:
            if fact_ids:
                kb_store.forget(fact_ids)
            if sender_ids:
                kb_store.forget_senders(sender_ids)
        except KBError:
            return _pick(hi, DB_DOWN["forget"])
        if self._last is not None and self._last[0] in fact_ids:
            self._last = None
        return _pick(hi, FORGOTTEN)

    def _ask_about(self, who, hi):
        facts = self._facts_for(who)[:ASK_LIMIT]
        if not facts:
            return self._nothing_about(who, hi)
        if len(facts) == 1:
            self._mention(facts[0].id)
        listed = " ".join(_read_out(f, hi) for f in facts)
        if hi:
            return f"{who} के बारे में मेरे पास ये बातें हैं: {listed}"
        name = "you" if who.casefold() in ME else who
        return f"Here is what I have about {name}: {listed}"

    def _why(self, hi):
        recent = self._recent_now()
        if recent is None:
            return _pick(hi, NOTHING_TO_EXPLAIN)
        fact = kb_store.get(recent[0])
        if fact is None:
            return _pick(hi, NOTHING_TO_EXPLAIN)
        if fact.source_kind == "browsing":   # learned from Chrome searches: the turn is stored browsed
            self.last_browsed = True
        if fact.private:                     # a private fact is explained only with the gate open (or a verified check)
            if not self._private_open():
                self._hidden = True
                return _pick(hi, ("Private items are locked, so I can't say.",
                                  "निजी जानकारी बंद है, इसलिए नहीं बता सकता।"))
            self.last_private = True
        if fact.source_kind == "web":        # a search result: say where it came from, with the full addresses
            refs = _addresses(fact.id)
            when = _when(fact.created_at, hi)
            if hi:
                if refs:
                    return f"मैंने इसे {when} को वेब खोज से सेव किया था: {', '.join(refs)}"
                return f"मैंने इसे {when} को वेब खोज से सेव किया था। पेज का पता मेरे पास नहीं है।"
            if refs:
                return f"I saved it from a web search on {when}: {', '.join(refs)}"
            return f"I saved it from a web search on {when}. I don't have the page address."
        if fact.source_kind == "calendar":   # a calendar fact: say where it came from, not when it was saved
            if hi:
                return f"यह आपके कैलेंडर से है: {_sentence(fact.note)}"
            return f"It comes from your calendar: {_sentence(fact.note)}"
        if fact.source_kind == "browsing":   # learned from Chrome searches: say the day, not the searches
            when = datetime.fromtimestamp(fact.created_at)
            if hi:
                return f"मैंने यह {when.day}/{when.month} को आपकी Chrome खोजों से समझा था।"
            return f"I picked it up from your Chrome searches on {when.day} {kb_search.MONTHS[when.month - 1]}."
        when = datetime.fromtimestamp(fact.created_at)
        if hi:
            return f"तुमने मुझे {when.day}/{when.month} को बताया था: {_sentence(fact.note)}"
        return f"You told me on {when.day} {MONTHS[when.month - 1]}: {_sentence(fact.note)}"

    def _correct(self, new, hi):
        recent = self._recent_now()
        old = kb_store.get(recent[0]) if recent is not None else None
        if old is None:
            return _pick(hi, NOTHING_RECENT)
        if old.source_kind == "browsing":    # learned from Chrome searches: the turn is stored browsed
            self.last_browsed = True
        if old.private:                      # a private fact is changed only with the gate open (or a verified check)
            if not self._private_open():
                self._hidden = True
                return _pick(hi, ("Private items are locked, so I didn't change that.",
                                  "निजी जानकारी बंद है, इसलिए मैंने वह नहीं बदला।"))
            self.last_private = True
        if len(new.split()) < MIN_WHOLE_WORDS or re.match(r"(?i)(?:it's|it is)\b", new):
            self._mention(old.id)                # still the fact being corrected
            return _pick(hi, WHOLE)
        level, reason = save_items.confidential(new)     # the new sentence is checked before any model sees it
        if level == "refuse":
            self.last_secret = True
            self._mention(old.id)                # nothing is changed; the fact stays the one being corrected
            return _refusal(reason, hi)
        private = level == "private"
        if private:
            self.last_secret = True
        fact, error = self._extract(new, hi, "change")
        if error is not None:
            return error
        try:
            replaced = kb_store.replace(old.id, fact, new, private=private or None)
        except KBError:
            return _pick(hi, DB_DOWN["change"])
        if not replaced.private:             # the user's own corrected words, saved open
            self._suggest(fact)
        self._mention(replaced.id)
        if hi:
            reply = f"बदल दिया। पहले था: {_sentence(old.note)} अब: {_sentence(replaced.note)}"
        else:
            reply = f"Changed. It was: {_sentence(old.note)} Now: {_sentence(replaced.note)}"
        if private:
            reply += (f" यह निजी लग रहा है ({reason}), इसलिए इसे private रखा है।" if hi
                      else f" I kept it private because it looks confidential ({reason}).")
        return reply
