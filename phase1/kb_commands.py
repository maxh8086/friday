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
import kb_store
import local_chat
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

# Replies: (English, Devanagari). The Devanagari one is used when the request contains Devanagari.
KEPT = ("Kept.", "ठीक है, रखा है।")
FORGOTTEN = ("Forgotten.", "भूल गई।")
UNDERSTOOD = ("I didn't understand that. Please say it again.", "यह मैं समझ नहीं पाई। कृपया फिर से कहो।")
NOTHING_RECENT = ("I have nothing recent to change.", "इस बारे में अभी कुछ नहीं है।")
NOTHING_TO_EXPLAIN = ("I have nothing recent to explain.", "इस बारे में अभी कुछ नहीं है।")
SORRY = ("I couldn't do that.", "यह मैं नहीं कर पाई।")
WHOLE = ('Say the whole correct sentence, for example "that\'s wrong, Priya is helping me with SVM".',
         'पूरा सही वाक्य कहो, जैसे "गलत है, प्रिया SVM में मेरी मदद कर रही है"।')
MIN_WHOLE_WORDS = 4         # a shorter correction ("it's Priya") would mean nothing when read back later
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


def match(text, pending=False, recent=False):
    """(command, argument) for a memory request, or None. Pure: no state, no model, no database.
    yes and no only count while a question is pending. why and correct only count when recent."""
    body, question = _body(text)
    if not body:
        return None
    if pending:
        kind = websearch.answer_kind(body)
        if kind is not None:
            return (kind, None)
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
# The state machine
# ---------------------------------------------------------------------------
def _plain(note):
    return " ".join(str(note or "").split()).rstrip(".!?")


def _sentence(note):
    return _plain(note) + "."


def _pick(hi, pair):
    return pair[1] if hi else pair[0]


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
        self._hidden = False                 # the last answer left private facts out: the locked note is added
        self._pending = None     # (fact ids, time) while a forget question waits for yes or no
        self._last = None        # (fact id, time) of the fact last mentioned: remember, ask with one, why, correct

    # --- state ----------------------------------------------------------------
    def clear(self):
        """Drop the pending question and the last-mentioned fact (the conversation was closed or switched)."""
        self._pending = None
        self._last = None

    def drop_pending(self):
        """A request that is not a memory command came in: an open forget question no longer applies."""
        self._pending = None

    def _pending_now(self):
        if self._pending is not None and self._now() - self._pending[1] <= PENDING_SECONDS:
            return self._pending
        return None

    def _recent_now(self):
        if self._last is not None and self._now() - self._last[1] <= RECENT_SECONDS:
            return self._last
        return None

    def answers(self, text):
        """True when text is the yes or no that an open forget question is waiting for."""
        found = match(text, pending=self._pending_now() is not None)
        return found is not None and found[0] in ("yes", "no")

    def matches(self, text):
        """True when handle would answer this text. No side effects."""
        return match(text, pending=self._pending_now() is not None,
                     recent=self._recent_now() is not None) is not None

    def _mention(self, fact_id):
        self._last = (fact_id, self._now())

    # --- entry point ------------------------------------------------------------
    def handle(self, text):
        """The reply for a memory request, or None when the text is not one (the caller carries on).
        A private fact is shown only while the gate is open; a closed gate asks Windows Hello first (when a private
        fact would be shown) and the reply says what was left out."""
        self.last_private = False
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
        found = match(text, pending=pending is not None, recent=self._recent_now() is not None)
        if found is None:
            self._pending = None
            return None
        command, argument = found
        try:
            if command == "yes":
                self._pending = None
                return self._forget_now(pending, hi)
            if command == "no":
                self._pending = None
                return _pick(hi, KEPT)
            self._pending = None
            if command == "remember":
                return self._remember(argument, hi)
            if command == "forget":
                return self._forget_ask(argument, hi)
            if command == "ask":
                return self._ask_about(argument, hi)
            if command == "why":
                return self._why(hi)
            return self._correct(argument, hi)
        except KBError:
            return _pick(hi, DB_DOWN["look"])
        except Exception as error:               # a memory problem never becomes a traceback in the chat
            log.warning("Memory command failed (%s)", type(error).__name__)
            return _pick(hi, SORRY)

    # --- the model turns one sentence into one fact ---------------------------------
    def _extract(self, sentence, hi, action):
        """(fact, None) or (None, reply). The model is only asked for the one fact; nothing is written here."""
        try:
            model = self._model()
            with hearing.generating(model):
                fact = kb_ontology.extract(sentence, model, self._ask)
        except local_chat.LocalError:
            return None, _pick(hi, MODEL_DOWN[action])
        if fact is None:
            return None, _pick(hi, UNDERSTOOD)
        return fact, None

    # --- commands -------------------------------------------------------------------
    def _remember(self, said, hi):
        fact, error = self._extract(said, hi, "save")
        if error is not None:
            return error
        try:
            saved = kb_store.remember(fact, said, now=self._now())
        except KBError:
            return _pick(hi, DB_DOWN["save"])
        self._mention(saved.id)
        return f"सेव किया: {_sentence(said)}" if hi else f"Saved: {_sentence(said)}"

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
        words = " ".join(_sentence(f.note) for f in facts)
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
        listed = " ".join(_sentence(f.note) for f in facts)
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
        if fact.private:                     # a private fact is explained only with the gate open (or a verified check)
            if not self._private_open():
                self._hidden = True
                return _pick(hi, ("Private items are locked, so I can't say.",
                                  "निजी जानकारी बंद है, इसलिए नहीं बता सकता।"))
            self.last_private = True
        when = datetime.fromtimestamp(fact.created_at)
        if hi:
            return f"तुमने मुझे {when.day}/{when.month} को बताया था: {_sentence(fact.note)}"
        return f"You told me on {when.day} {MONTHS[when.month - 1]}: {_sentence(fact.note)}"

    def _correct(self, new, hi):
        recent = self._recent_now()
        old = kb_store.get(recent[0]) if recent is not None else None
        if old is None:
            return _pick(hi, NOTHING_RECENT)
        if old.private:                      # a private fact is changed only with the gate open (or a verified check)
            if not self._private_open():
                self._hidden = True
                return _pick(hi, ("Private items are locked, so I didn't change that.",
                                  "निजी जानकारी बंद है, इसलिए मैंने वह नहीं बदला।"))
            self.last_private = True
        if len(new.split()) < MIN_WHOLE_WORDS or re.match(r"(?i)(?:it's|it is)\b", new):
            self._mention(old.id)                # still the fact being corrected
            return _pick(hi, WHOLE)
        fact, error = self._extract(new, hi, "change")
        if error is not None:
            return error
        try:
            replaced = kb_store.replace(old.id, fact, new)
        except KBError:
            return _pick(hi, DB_DOWN["change"])
        self._mention(replaced.id)
        if hi:
            return f"बदल दिया। पहले था: {_sentence(old.note)} अब: {_sentence(replaced.note)}"
        return f"Changed. It was: {_sentence(old.note)} Now: {_sentence(replaced.note)}"
