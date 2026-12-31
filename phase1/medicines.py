"""
Medicines, stage 1: each person's medicines and times, the follow-up for each dose, and the records. By voice and
typing, in English, Hinglish and Hindi. Friday reminds and records; she never advises on a dose.

The store is data\\medicines.bin, encrypted with Windows DPAPI for this user (google_auth.protect). A damaged file raises
StoreError and is never overwritten. Every function that depends on the time takes `now`; nothing reads the clock
except when no time is passed. Nothing here logs names, medicine names or the text of a request.

handle(text, now) returns the Reply for a medicine sentence, or None when the text is not one (reminders and ordinary
chat are never one). A Reply with `confirm` set is stored only by confirm(), after a yes.
"""

import json
import os
import re
import threading
import time
import uuid
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, time as dtime
from pathlib import Path

import google_auth
import router

HERE = Path(__file__).parent
PATH = HERE / "data" / "medicines.bin"          # read at call time; tests point it at a temporary folder
OWNER = ""                                       # the owner's person key
KEEP_SECONDS = 90 * 86400                        # records older than this are dropped on save
ASK_WINDOW = 120                                 # a bare yes or no counts this long after the person was asked
MISSED_AFTER = 3 * 3600                          # a dose with no yes by T+3h is missed
ASK_EVERY = 3600                                 # asks come at T, T+1h, T+2h
ASK_GAP = 120                                    # two asks (to anyone) are at least this far apart
STATES = ("open", "taken", "skipped", "missed")
_lock = threading.RLock()

ALARM = "I can only remind while this computer is on. If it matters, set a phone alarm too."
ADVICE = ("I only remind and record medicines. For anything about the medicine or dose, "
          "ask your doctor or pharmacist.")
FORMS = ("Try: 'add medicine BP ki goli for Papa at 9 am', 'Papa ki dawai, BP ki goli, subah 9 baje', "
         "'stop medicine BP ki goli for Papa', 'Papa ki dawaiyan', 'Papa ki dawai ka record', 'le li', "
         "'Papa, skip', 'baad mein'.")
REFUSED = "I couldn't set that. Give a time with am, pm, subah or raat. " + FORMS
UNREADABLE = "I couldn't read the medicines file."

# ---------------------------------------------------------------------------
# Public types
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Change:
    """A medicine change read from the user, stored only by confirm() after a yes. kind: "add" | "stop"."""
    kind: str
    person: str
    medicine: str
    times: tuple = ()
    reason: str = ""                 # "for BP": kept on the medicine's record; never in a dose line or the missed news
    follow: str = "each"             # "each" (asks at T, T+1h, T+2h) or "missed" (reminds at T, asks once at T+2h)
    labels: tuple = ()               # the words and the time per slot: "after breakfast, 9 am", "9 am"


@dataclass(frozen=True)
class Ask:
    """What to say for one person's doses due at one time. person is "" for the owner. kind: "ask" (yes or no, "dawai le
    li?"), "remind" (a line, "dawai ka time ho gaya") or "when" (the time, "dawai kitne baje li?")."""
    person: str
    text: str
    dose_ids: tuple
    kind: str = "ask"


@dataclass(frozen=True)
class Intake:
    """A registration waiting for its next answer (60 s). step: the question asked: "name", "reason", "time", "meal",
    "confirm", "follow". reason None means not asked yet, "" means skipped. slots: (time, label, approximate) per dose
    time. pending: (part, count) approximate parts still waiting for "before or after <meal>?"."""
    kind: str
    person: str
    name: str | None
    reason: str | None
    step: str
    slots: tuple = ()
    pending: tuple = ()
    confirmed: bool = False
    follow: str | None = None

    @property
    def times(self):
        return tuple(time for time, _label, _approx in self.slots)


@dataclass(frozen=True)
class Reply:
    text: str
    confirm: Change | None = None
    needs_unlock: bool = False
    wait: Intake | None = None      # the question asked: the next sentence (within 60 s) answers it


class StoreError(Exception):
    """The medicines file could not be read or written. Its message is safe to show."""


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------
def _empty():
    return {"version": 1, "medicines": [], "doses": [], "last_ask": None, "noted": []}


def _check(data):
    """Raises StoreError unless the data has the shape this module writes."""
    try:
        if not isinstance(data, dict) or not isinstance(data.get("medicines"), list):
            raise ValueError("medicines")
        if not isinstance(data.get("doses"), list):
            raise ValueError("doses")
        for med in data["medicines"]:
            if not (isinstance(med["person"], str) and isinstance(med["name"], str) and isinstance(med["id"], str)
                    and isinstance(med["times"], list) and isinstance(med["active"], bool)):
                raise ValueError("medicine")
            float(med["added"])
        for dose in data["doses"]:
            if dose["state"] not in STATES or not isinstance(dose["person"], str):
                raise ValueError("dose")
            float(dose["due"])
            int(dose["asks"])
            bool(dose["told"])
        last = data.get("last_ask")
        if last is not None and (not isinstance(last, dict) or not isinstance(last["person"], str)):
            raise ValueError("last_ask")
    except (KeyError, TypeError, ValueError) as error:
        raise StoreError(UNREADABLE) from error


def load():
    """The stored data, or an empty store when there is no file. A damaged file raises StoreError and is left alone."""
    if not PATH.exists():
        return _empty()
    try:
        data = json.loads(google_auth.unprotect(PATH.read_bytes()).decode("utf-8"))
    except (OSError, ValueError, google_auth.GoogleError) as error:
        raise StoreError(UNREADABLE) from error
    _check(data)
    data.setdefault("noted", [])
    data.setdefault("last_ask", None)
    return data


def save(data, now=None):
    """Writes the whole store, encrypted, through a temporary file. Records older than 90 days are dropped."""
    now = time.time() if now is None else now
    data["version"] = 1
    data["doses"] = [dose for dose in data["doses"] if dose["due"] >= now - KEEP_SECONDS]
    try:
        payload = google_auth.protect(json.dumps(data).encode("utf-8"))
        PATH.parent.mkdir(parents=True, exist_ok=True)
        temporary = PATH.with_name(PATH.name + ".tmp")
        temporary.write_bytes(payload)
        os.replace(temporary, PATH)
    except (OSError, google_auth.GoogleError) as error:
        raise StoreError("I couldn't save the medicines file.") from error


# ---------------------------------------------------------------------------
# Words and times
# ---------------------------------------------------------------------------
PUNCT = re.compile(r"[.!?;\"()\[\]{}\u0964\u0965]")
DEV_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
OWNER_W = r"(?:my|meri|mera|मेरी|मेरा)"
DAWAI_W = r"(?:dawaiyan|dawaiyaan|dawai|dawa|dawaai|medicines?|दवाइयाँ|दवाइयां|दवाई|दवा)"
KI_W = r"(?:ki|ka|की|का)"
OWNER_NAMES = {"i", "me", "my", "meri", "mera", "main", "मैं", "मेरी", "मेरा"}
# the family words that are one person each, whatever the spelling (Hindi or Latin)
FAMILY = {"papa": "papa", "पापा": "papa", "mummy": "mummy", "mom": "mummy", "मम्मी": "mummy", "मम्मा": "mummy",
          "dadi": "dadi", "दादी": "dadi", "dada": "dada", "दादा": "dada", "nani": "nani", "नानी": "nani",
          "nana": "nana", "नाना": "nana"}
FAMILY_KEYS = set(FAMILY.values())
RECORD_TAIL = r"(?:ka record|का रिकॉर्ड|का रिकार्ड|records?)"
NE = {"ne", "ने"}
SUBAH = {"subah", "savere", "सुबह"}
RAAT = {"raat", "रात"}
DAYPART_W = r"subah|savere|sham|shaam|raat|dopahar|सुबह|शाम|रात|दोपहर"
HOUR_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5, "chhah": 6,
    "saat": 7, "aath": 8, "nau": 9, "das": 10, "gyarah": 11, "barah": 12,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "पांच": 5, "छह": 6, "सात": 7, "आठ": 8, "नौ": 9,
    "दस": 10, "ग्यारह": 11, "बारह": 12,
}
HOUR_ALT = "|".join(re.escape(w) for w in sorted(HOUR_WORDS, key=len, reverse=True))
TIME_RE = re.compile(
    rf"(?<![A-Za-z0-9])(?:(?P<p1>{DAYPART_W})\s+)?"
    rf"(?P<h>\d{{1,2}}(?!\d)|(?:{HOUR_ALT})(?![a-z]))"
    r"(?::(?P<m>\d{2}))?"
    r"(?:\s*(?P<ap>[ap])\s?m(?![a-z]))?"
    r"(?:\s*(?P<baje>baje|bje|बजे))?"
    rf"(?:\s+(?P<p2>{DAYPART_W}))?",
    re.I)
REMIND = re.compile(r"\bremind me\b|\bset (?:an? )?reminder\b|\badd (?:an? )?reminder\b|yaad\s+dil|याद\s*दिला",
                    re.I)
MED_WORD = re.compile(r"\b(?:dawai|dawaiyan|dawa|dawaai|medicines?|goli|goliyan|pills?|dose|dosage)\b"
                      r"|दवा|गोली", re.I)
TABLET = re.compile(r"\btablets?\b", re.I)
# common medicine names: they count only with a take word ("should I take paracetamol?"), so "what is
# paracetamol made of" stays ordinary chat
COMMON_MED = re.compile(r"\b(?:paracetamol|crocin|dolo|ibuprofen|aspirin|combiflam|antibiotics?|insulin|"
                        r"metformin)\b|पैरासिटामोल|क्रोसिन", re.I)
COMMON_TAKE = re.compile(r"\b(?:take|lena|lun|khana|khaun)\b", re.I)
TAKE_WORD = re.compile(r"\b(?:take|lena|khana|le|lun)\b", re.I)
QUESTION_WORD = re.compile(r"\?|^(?:can|should|is|kya|how|kab|kitni|kitne|kitna|do|does|will)\b"
                           r"|\b(?:bhool|bhul|missed|double)\b", re.I)

TAKEN = {"le li", "haan le li", "haan le liya", "le liya", "taken", "i took it", "took it", "dawai le li",
         "dawai le liya", "ले ली", "ले लिया", "हाँ ले ली", "हां ले ली", "हाँ ले लिया", "हां ले लिया"}
YES = {"haan", "yes", "हाँ", "हां"}                  # bare: only within ASK_WINDOW of the question
NO = {"nahi", "abhi nahi", "नहीं", "अभी नहीं"}        # bare: only within ASK_WINDOW; a named "Papa, nahi" is later
LATER = {"baad mein", "baad me", "later", "बाद में"}
SKIP = {"skip", "skip it", "aaj skip", "स्किप"}


def _clean(text, apostrophe=False):
    """The text with punctuation and commas as spaces, spaces collapsed, case kept. Devanagari digits become ASCII,
    and 9.30 becomes 9:30. The apostrophe is dropped unless asked for."""
    s = (text or "").replace("’", "'").translate(DEV_DIGITS)
    s = re.sub(r"(?<=\d)\.(?=\d)", ":", s)
    if not apostrophe:
        s = s.replace("'", "")
    s = PUNCT.sub(" ", s.replace(",", " "))
    return " ".join(s.split())


def _name(raw):
    """A person as typed, or OWNER for "my" and "I"."""
    text = raw.strip()
    return OWNER if text.casefold() in OWNER_NAMES else text


def _key(name):
    """The person key: the owner's is OWNER; the family words share one key across spellings; otherwise casefold."""
    text = (name or "").strip().casefold()
    if text in OWNER_NAMES:
        return OWNER
    return FAMILY.get(text, text)


def _hm(hour, minute):
    ampm = "am" if hour < 12 else "pm"
    shown = hour % 12 or 12
    return f"{shown} {ampm}" if minute == 0 else f"{shown}:{minute:02d} {ampm}"


def _clock(ts):
    moment = datetime.fromtimestamp(ts)
    return _hm(moment.hour, moment.minute)


def _clock_full(ts):
    """'9:00 am': the form used in the missed news."""
    moment = datetime.fromtimestamp(ts)
    ampm = "am" if moment.hour < 12 else "pm"
    return f"{moment.hour % 12 or 12}:{moment.minute:02d} {ampm}"


def _times_text(times):
    parts = [_hm(*map(int, text.split(":"))) for text in times]
    if len(parts) == 1:
        return parts[0]
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def _time_of(match):
    """'HH:MM' for a time match, or None when it has no am, pm or day part or is not a clock time."""
    hour_text = match.group("h")
    hour = int(hour_text) if hour_text.isdigit() else HOUR_WORDS[hour_text.casefold()]
    minute = int(match.group("m") or 0)
    if minute > 59:
        return None
    ap = match.group("ap")
    part = match.group("p1") or match.group("p2")
    if ap:
        if not 1 <= hour <= 12:
            return None
        resolved = hour % 12 + (12 if ap.casefold() == "p" else 0)
    elif part:
        if not 1 <= hour <= 12:
            return None
        part = part.casefold()
        if part in SUBAH:
            resolved = hour % 12
        elif part in RAAT and hour == 12:
            resolved = 0
        else:
            resolved = hour % 12 + 12
    else:
        return None
    return f"{resolved:02d}:{minute:02d}"


def _split(text):
    """(name, for_who, times, bad, reason) from the words after the verb. A word-hour with no am, pm or day part is not
    a time; a digit hour with none is a bad time (refused). A reason is "for <person> for <reason>" (English), or the
    one word before "ke liye" / "के लिए" (Hinglish, Hindi)."""
    spans = []
    for match in TIME_RE.finditer(text):
        marked = match.group("ap") or match.group("p1") or match.group("p2") or match.group("baje")
        if not match.group("h").isdigit() and not marked:
            continue
        spans.append(match)
    times, bad = [], False
    for match in spans:
        value = _time_of(match)
        if value is None:
            bad = True
        else:
            times.append(value)
    head = text[:spans[0].start()] if spans else text
    head = re.sub(r"\s+(?:at|and)$", "", head.strip(), flags=re.I)
    named = re.fullmatch(r"(?P<name>.*?)\s+for\s+(?P<who>\S+)(?:\s+for\s+(?P<reason>.+))?", head, re.I)
    if named:
        return (named.group("name").strip(), named.group("who"), sorted(set(times)), bad,
                (named.group("reason") or "").strip())
    ke = re.fullmatch(r"(?P<name>.+?)\s+(?P<reason>\S+)\s+(?:ke\s+liye|के\s+लिए)", head, re.I)
    if ke:
        return ke.group("name").strip(), None, sorted(set(times)), bad, ke.group("reason")
    return head.strip(), None, sorted(set(times)), bad, ""


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------
def _classify(phrase):
    """'taken', 'yes', 'no', 'later' or 'skip' for a whole answer phrase, else None."""
    p = _clean(phrase).casefold()
    if p in TAKEN:
        return "taken"
    if p in YES:
        return "yes"
    if p in NO:
        return "no"
    if p in LATER:
        return "later"
    if p in SKIP:
        return "skip"
    return None


def _answer_parts(text):
    """(name or None, kind, bare) for a whole answer sentence, else None. A name is the first word, optionally
    followed by "ne"; the rest must be an answer phrase."""
    words = _clean(text).casefold().split()
    if not words:
        return None
    kind = _classify(" ".join(words))
    if kind:
        return None, kind, True
    if len(words) >= 3 and words[1] in NE:
        rest = words[2:]
    elif len(words) >= 2:
        rest = words[1:]
    else:
        return None
    kind = _classify(" ".join(rest))
    if kind:
        return words[0], kind, False
    return None


def _add_or_bad(name, who, times, bad, reason=""):
    if bad:
        return ("add_bad", None)                      # a digit hour with no am or pm: refused with the forms
    return ("add", Change("add", who, name, tuple(times), reason))


def _parse_request(text):
    """('add', Change) | ('add_bad', None) | ('stop', Change) | ('records', key or None) | None. Pure: no file."""
    raw = (text or "").replace("’", "'")
    segments = [part for part in (_clean(piece) for piece in raw.split(",")) if part]
    if len(segments) >= 2:
        head = re.fullmatch(rf"(?P<who>.+?)\s+{KI_W}\s+{DAWAI_W}", segments[0], re.I)
        owner = re.fullmatch(rf"{OWNER_W}\s+{DAWAI_W}", segments[0], re.I)
        if head or owner:
            who = OWNER if owner else _name(head.group("who"))
            name, _for, times, bad, reason = _split(" ".join(segments[1:]))
            return _add_or_bad(name, who, times, bad, reason)
    text_clean = _clean(raw)
    text_apos = _clean(raw, apostrophe=True)
    if re.fullmatch(r"medicine records|list medicines", text_clean, re.I):
        return ("records", None)
    mine = re.fullmatch(rf"{OWNER_W}\s+{DAWAI_W}(?:\s+{RECORD_TAIL})?|did i take (?:my|the)\s+{DAWAI_W}",
                        text_clean, re.I)
    if mine:
        return ("records", OWNER)
    possessive = re.fullmatch(rf"(?P<who>.+?)'s\s+{DAWAI_W}(?:\s+{RECORD_TAIL})?", text_apos, re.I)
    if possessive:
        return ("records", _name(possessive.group("who")))
    added = re.fullmatch(rf"(?:add (?:a |an )?{DAWAI_W}|{OWNER_W} {DAWAI_W})\s+(?P<rest>.+)", text_clean, re.I)
    if added:
        name, for_who, times, bad, reason = _split(added.group("rest"))
        who = _name(for_who) if for_who else OWNER
        return _add_or_bad(name, who, times, bad, reason)
    stopped = re.fullmatch(rf"(?:stop|remove) (?:a )?{DAWAI_W}\s+(?P<rest>.+)", text_clean, re.I)
    if stopped:
        name, for_who, _times, _bad, _reason = _split(stopped.group("rest"))
        return ("stop", Change("stop", _name(for_who) if for_who else OWNER, name)) if name else None
    stopped = re.fullmatch(rf"(?P<who>.+?)\s+{KI_W}\s+(?P<name>.+?)\s+(?:band karo|band kar do|band karein)",
                           text_clean, re.I)
    if stopped:
        return ("stop", Change("stop", _name(stopped.group("who")), stopped.group("name")))
    named = re.fullmatch(rf"(?P<who>.+?)\s+{KI_W}\s+{DAWAI_W}(?:\s+{RECORD_TAIL})?", text_clean, re.I)
    if named:
        return ("records", _name(named.group("who")))
    named = re.fullmatch(r"did (?P<who>.+?) take (?:the |my |his |her )?(?:medicine|dawai)", text_clean, re.I)
    if named:
        return ("records", _name(named.group("who")))
    named = re.fullmatch(r"what medicines does (?P<who>.+?) take", text_clean, re.I)
    if named:
        return ("records", _name(named.group("who")))
    return None

def _stored_names():
    """The stored medicine names, or none when the file cannot be read (is_request never raises)."""
    try:
        return [med["name"] for med in load()["medicines"] if med["name"]]
    except Exception:
        return []


def is_answer(text):
    """True for a bare or named answer phrase (taken, yes, no, later, skip), not a reminder. Reads no file."""
    raw = text or ""
    return not REMIND.search(raw) and _answer_parts(raw) is not None


def _is_medicine_talk(text):
    """True for a sentence about a medicine: a medicine word; a tablet with a take word; or a stored medicine's name
    with a question or take word. Other questions are ordinary chat."""
    if MED_WORD.search(text) or (TABLET.search(text) and TAKE_WORD.search(text)):
        return True
    if COMMON_MED.search(text) and COMMON_TAKE.search(text):
        return True
    if not (TAKE_WORD.search(text) or QUESTION_WORD.search(text)):
        return False
    low = _clean(text).casefold()
    return any(re.search(rf"(?<!\w){re.escape(name.casefold())}(?!\w)", low) for name in _stored_names())

def is_request(text):
    """True for a medicine command, a records request, a medicine answer or a medicine question. Reads no file."""
    raw = text or ""
    if start(raw) is not None:
        return True
    if REMIND.search(raw):
        return False
    answer = _answer_parts(raw)
    if answer and answer[1] in ("taken", "later", "skip"):      # a bare or named yes or no is not a command
        return True
    if _parse_request(raw) is not None:
        return True
    return _is_medicine_talk(raw)


# ---------------------------------------------------------------------------
# Doses: the schedule and the missed rule
# ---------------------------------------------------------------------------
def _people(data):
    """The keys of everyone with a medicine: the owner first, then the others in the order they were added."""
    keys = []
    for med in data["medicines"]:
        if med["person"] not in keys:
            keys.append(med["person"])
    return sorted(keys, key=lambda key: key != OWNER)


def _display(data, key):
    for med in data["medicines"]:
        if med["person"] == key and med.get("who"):
            return med["who"]
    return key[:1].upper() + key[1:]


def _sync(data, now):
    """Creates today's doses for each active medicine (not before it was added) and marks open doses past T+3h as
    missed. Returns True when anything changed."""
    changed = False
    today = datetime.fromtimestamp(now).date()
    last = data.get("synced_on")
    if last is None:
        start = today
    else:                                             # days the PC was off get their doses too (7 days at most)
        start = min(max(date.fromisoformat(last) + timedelta(days=1), today - timedelta(days=7)), today)
    have = {(dose["medicine"], dose["due"]) for dose in data["doses"]}
    for offset in range((today - start).days + 1):
        day = start + timedelta(days=offset)
        for med in data["medicines"]:
            if not med["active"]:
                continue
            for text in med["times"]:
                hour, minute = (int(part) for part in text.split(":"))
                due = datetime.combine(day, dtime(hour, minute)).timestamp()
                if due < med["added"] or (med["id"], due) in have:
                    continue
                have.add((med["id"], due))
                data["doses"].append({"id": uuid.uuid4().hex, "medicine": med["id"], "person": med["person"],
                                      "name": med["name"], "due": due, "state": "open", "taken_at": None,
                                      "asks": 0, "told": False, "reminded": False, "when": "none",
                                      "when_asked": False})
                changed = True
    if last != today.isoformat():
        data["synced_on"] = today.isoformat()
        changed = True
    for dose in data["doses"]:
        if dose["state"] == "open" and now >= dose["due"] + MISSED_AFTER:
            dose["state"] = "missed"
            dose["told"] = False
            changed = True
    last_when = data.get("last_when")
    if last_when and now - last_when["at"] > WHEN_WINDOW:
        for dose in data["doses"]:
            if dose["id"] in last_when["ids"] and dose.get("when") == "asked":
                dose["when"] = "unanswered"
                changed = True
    return changed


def tick(now=None):
    """Brings the doses up to date for `now`: creates today's doses and marks the missed ones."""
    now = time.time() if now is None else now
    with _lock:
        data = load()
        if _sync(data, now):
            save(data, now)


def asked(dose_ids, now=None):
    """Records that Friday asked about these doses (one person's) at `now`."""
    now = time.time() if now is None else now
    with _lock:
        data = load()
        ids = set(dose_ids)
        person = None
        for dose in data["doses"]:
            if dose["id"] in ids:
                dose["asks"] += 1
                dose["slot"] = int((now - dose["due"]) // ASK_EVERY)
                person = person if person is not None else dose["person"]
        if person is not None:
            data["last_ask"] = {"person": person, "at": now}
        save(data, now)


# ---------------------------------------------------------------------------
# Answers
# ---------------------------------------------------------------------------
def _apply_answer(data, now, name, kind, bare):
    """(Reply or None, changed) for an answer. A bare yes or no needs the last question to be within the window."""
    last = data["last_ask"]
    if bare and kind in ("yes", "no"):
        if not last or not 0 <= now - last["at"] <= ASK_WINDOW:
            return None, False
        targets = [last["person"]]
    elif name:
        targets = [_key(name)] if _key(name) in _people(data) else []
    else:
        targets = ([last["person"]] if last else []) + [OWNER]
    for target in targets:
        due = [dose for dose in data["doses"]
               if dose["person"] == target and dose["state"] == "open" and dose["due"] <= now]
        if due:
            break
    else:
        return None, False
    who = "You" if target == OWNER else _display(data, target)
    if kind in ("taken", "yes"):
        for dose in due:
            dose["state"] = "taken"
            dose["taken_at"] = now
        return Reply(f"Noted. {who} took the medicine at {_clock(now)}."), True
    if kind == "skip":
        for dose in due:
            dose["state"] = "skipped"
        return Reply("Okay, skipped it."), True
    return Reply("Okay, I'll ask again later."), False


def _follow_of(data, dose):
    med = next((item for item in data["medicines"] if item["id"] == dose["medicine"]), None)
    return (med or {}).get("follow", "each")


def _group_ids(data, dose, states):
    return tuple(other["id"] for other in data["doses"]
                 if other["person"] == dose["person"] and other["state"] in states and other["due"] == dose["due"])


def _ask_for(data, dose, kind, ids):
    name = "" if dose["person"] == OWNER else _display(data, dose["person"])
    words = {"remind": "dawai ka time ho gaya.", "when": "dawai kitne baje li?", "ask": "dawai le li?"}[kind]
    text = words[:1].upper() + words[1:] if not name else f"{name}, {words}"
    return Ask(name, text, ids, kind)


def next_ask(now=None):
    """The next thing to say about a dose, or None. One question at a time (ASK_GAP apart). "each" medicines: asked at
    the time and each hour after, until a yes, a skip, or the missed mark at T+3h. "missed" medicines: a reminder at the
    time, then one question at T+2h if nothing was recorded. Once a dose is missed, the time is asked once ("when").
    The caller asks only while someone is at the computer."""
    now = time.time() if now is None else now
    with _lock:
        data = load()
        if _sync(data, now):
            save(data, now)
        last = data["last_ask"]
        if last and 0 <= now - last["at"] < ASK_GAP:
            return None
        doses = sorted(data["doses"], key=lambda item: item["due"])
        for dose in doses:
            if dose["state"] != "open" or dose["due"] > now:
                continue
            if _follow_of(data, dose) == "missed":
                if not dose.get("reminded"):
                    return _ask_for(data, dose, "remind", _group_ids(data, dose, ("open",)))
                if dose["asks"] == 0 and dose["due"] + 2 * ASK_EVERY <= now < dose["due"] + MISSED_AFTER:
                    return _ask_for(data, dose, "ask", _group_ids(data, dose, ("open",)))
                continue
            slot = int((now - dose["due"]) // ASK_EVERY)
            if slot >= MISSED_AFTER // ASK_EVERY or slot <= dose.get("slot", -1):
                continue                                  # past the last hour, or already asked in this hour
            return _ask_for(data, dose, "ask", _group_ids(data, dose, ("open",)))
        for dose in doses:
            if dose["state"] == "missed" and dose.get("when", "none") == "none" and not dose.get("when_asked"):
                return _ask_for(data, dose, "when", _group_ids(data, dose, ("missed",)))
        return None


def reminded(dose_ids, now=None):
    """Records that the time reminder was said for these doses (a "missed" medicine)."""
    ids = set(dose_ids)
    with _lock:
        data = load()
        for dose in data["doses"]:
            if dose["id"] in ids:
                dose["reminded"] = True
        save(data, time.time() if now is None else now)


def when_asked(dose_ids, now=None):
    """Records that "dawai kitne baje li?" was asked for these missed doses; a time answer counts for two minutes."""
    now = time.time() if now is None else now
    ids = set(dose_ids)
    with _lock:
        data = load()
        person = None
        for dose in data["doses"]:
            if dose["id"] in ids:
                dose["when"] = "asked"
                dose["when_asked"] = True
                person = person if person is not None else dose["person"]
        if person is not None:
            data["last_when"] = {"ids": sorted(ids), "at": now, "person": person}
        save(data, now)


def _news_due(dose, now):
    """The owner is told of a missed dose once the time question is answered "not taken" or went unanswered, or when it
    could not be asked by the end of the day. A time given means no news."""
    when = dose.get("when", "none")
    if when in ("not_taken", "unanswered"):
        return True
    if when == "none":
        here = datetime.fromtimestamp(now)
        return here.date() > datetime.fromtimestamp(dose["due"]).date() or here.hour >= 23
    return False


def owner_news(now=None):
    """(message, dose_ids) for each missed dose the owner has not been told about (see _news_due). Several misses of one
    person at one time are one message. Call news_told(dose_ids) once it is said."""
    now = time.time() if now is None else now
    with _lock:
        data = load()
        if _sync(data, now):
            save(data, now)
        groups = {}
        for dose in sorted(data["doses"], key=lambda item: item["due"]):
            if dose["state"] == "missed" and not dose["told"] and _news_due(dose, now):
                groups.setdefault((dose["person"], dose["due"]), []).append(dose)
        news = []
        for (person, due), doses in groups.items():
            who = "You" if person == OWNER else _display(data, person)
            message = f"{who} did not confirm the {_clock_full(due)} medicine."
            if all(dose["asks"] == 0 and dose.get("when", "none") == "none" for dose in doses):
                message += " I couldn't ask."
            news.append((message, tuple(dose["id"] for dose in doses)))
        return news


def _when_time(clean, due, now):
    """The clock time of a short answer on the dose's day: the one at or before now, nearest the dose. "future" when
    the time is not yet reached, None when there is no time."""
    if len(clean.split()) > 4:
        return None
    match = re.search(r"(?<!\d)(\d{1,2})(?::(\d{2}))?(?!\d)\s*(am|pm)?", clean)
    if not match:
        return None
    hour, minute, ampm = int(match.group(1)), int(match.group(2) or 0), match.group(3)
    if hour > 23 or minute > 59 or (ampm and not 1 <= hour <= 12):
        return None
    if ampm:
        hours = [hour % 12 + (12 if ampm == "pm" else 0)]
    elif hour == 0 or hour >= 13:
        hours = [hour]
    else:
        hours = [hour % 12, hour % 12 + 12]
    day = datetime.fromtimestamp(due).date()
    stamps = [datetime.combine(day, dtime(item, minute)).timestamp() for item in hours]
    past = [stamp for stamp in stamps if stamp <= now]
    if not past:
        return "future"
    return min(past, key=lambda stamp: abs(stamp - due))


def _when_answer(raw, now):
    """The answer to "dawai kitne baje li?" for a missed dose asked within two minutes: "abhi li" (taken now), "nahi li"
    or "not taken" (stays missed, the owner is told), "skip", or a time (taken then). None for anything else, and when
    the medicines file cannot be read (an ordinary sentence is never refused for it)."""
    clean = _clean(raw).casefold()
    if not WHEN_WORDS.search(clean):
        return None
    try:
        with _lock:
            data = load()
            last = data.get("last_when")
            if not last or not 0 <= now - last["at"] <= WHEN_WINDOW:
                return None
            doses = [dose for dose in data["doses"] if dose["id"] in last["ids"] and dose.get("when") == "asked"]
            if not doses:
                return None
            who = "You" if doses[0]["person"] == OWNER else _display(data, doses[0]["person"])
            if clean in ("abhi li", "abhi", "now", "abhi liya"):
                for dose in doses:
                    dose.update(state="taken", taken_at=now, when="now")
                reply = Reply(f"Noted. {who} took the medicine at {_clock(now)}.")
            elif clean in ("nahi li", "not taken", "nahi", "nahi liya"):
                for dose in doses:
                    dose["when"] = "not_taken"
                reply = Reply("Okay, it stays missed.")
            elif clean == "skip":
                for dose in doses:
                    dose.update(state="skipped", when="skip")
                reply = Reply("Okay, skipped it.")
            else:
                taken = _when_time(clean, doses[0]["due"], now)
                if taken is None:
                    return None                           # not an answer: the question stays open
                if taken == "future":
                    last["tries"] = last.get("tries", 0) + 1
                    if last["tries"] < 2:
                        save(data, now)
                        name = "" if doses[0]["person"] == OWNER else _display(data, doses[0]["person"])
                        return Reply(f"{name}, dawai kitne baje li?" if name else "Dawai kitne baje li?")
                    for dose in doses:
                        dose["when"] = "unanswered"
                    reply = Reply("Okay, it stays missed.")
                else:
                    for dose in doses:
                        dose.update(state="taken", taken_at=taken, when="time")
                    reply = Reply(f"Noted. {who} took the medicine at {_clock(taken)}.")
            save(data, now)
            return reply
    except StoreError:
        return None


def news_told(dose_ids):
    """Marks these missed doses as told, so the owner is not told again."""
    ids = set(dose_ids)
    with _lock:
        data = load()
        changed = False
        for dose in data["doses"]:
            if dose["id"] in ids and not dose["told"]:
                dose["told"] = True
                changed = True
        if changed:
            save(data)


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------
def _med_text(med):
    labels = med.get("labels") or [_hm(*map(int, text.split(":"))) for text in med["times"]]
    text = f"{med['name']} at {_join(labels)}"
    if med.get("reason"):
        text += f" (for {med['reason']})"
    return text + f", {_follow_text(med.get('follow', 'each'))}"


def _person_text(data, key, now):
    who = "Your" if key == OWNER else f"{_display(data, key)}'s"
    lines = []
    meds = [med for med in data["medicines"] if med["person"] == key and med["active"]]
    if meds:
        lines.append(f"{who} medicines: " + "; ".join(_med_text(med) for med in meds) + ".")
    recent = sorted((dose for dose in data["doses"] if dose["person"] == key and dose["due"] >= now - 7 * 86400),
                    key=lambda dose: dose["due"])
    for dose in recent:
        if dose["state"] == "taken":
            state = f"taken at {_clock(dose['taken_at'])}"
        elif dose["state"] == "skipped":
            state = "skipped"
        elif dose["state"] == "missed":
            state = "missed"
        else:
            state = "not taken yet" if dose["due"] <= now else "due later"
        lines.append(f"{_clock(dose['due'])} {dose['name']}: {state}.")
    if not lines:
        return f"Nothing is recorded for {'you' if key == OWNER else _display(data, key)}."
    return " ".join(lines)


def records(person, now=None):
    """The records for one person ('' is the owner) or, with person None, for everyone. Shows names and times only."""
    now = time.time() if now is None else now
    with _lock:
        data = load()
        if person is None:
            return " ".join(_person_text(data, key, now) for key in _people(data)) or "No medicines are set up."
        return _person_text(data, _key(person), now)


# ---------------------------------------------------------------------------
# Replies and confirmation
# ---------------------------------------------------------------------------
def _reply_for(data, request, now):
    kind, payload = request
    if kind == "add_bad":
        return Reply(REFUSED)
    if kind == "add":
        return _advance(intake_from_change(payload))
    if kind == "stop":
        change = payload
        who = change.person or "you"
        key = _key(change.person)
        found = [med for med in data["medicines"] if med["person"] == key and med["active"]
                 and med["name"].casefold() == change.medicine.casefold()]
        if not found:
            return Reply(f"I don't have {change.medicine} for {who}.")
        return Reply(f"Stop {change.medicine} for {who}? Yes or no.", confirm=change)
    if payload is None:
        return Reply("", needs_unlock=True)
    key = _key(payload)
    if key != OWNER and key not in FAMILY_KEYS and key not in _people(data):
        return Reply(f"{ADVICE} {FORMS}")             # a name nobody has medicines for: not ours to record
    return Reply(_person_text(data, key, now))



# ---------------------------------------------------------------------------
# Registration dialog: approximate times (part of the day + meal), exact times, counts, the follow-up choice
# ---------------------------------------------------------------------------
SCHEDULE = {("before", "breakfast"): "08:00", ("after", "breakfast"): "09:00",
            ("before", "lunch"): "13:00", ("after", "lunch"): "14:00",
            ("before", "evening tea"): "17:00", ("after", "evening tea"): "18:00",
            ("before", "dinner"): "20:00", ("after", "dinner"): "21:00"}
MEAL_OF_PART = {"morning": "breakfast", "afternoon": "lunch", "evening": "evening tea", "night": "dinner"}
PART_WORD = re.compile(r"\b(morning|afternoon|evening|night|subah|savere|dopahar|shaam|raat)\b(?:\s+(\d))?"
                       r"|(सुबह|दोपहर|शाम|रात)(?:\s+(\d))?", re.I)
PART_OF_WORD = {"morning": "morning", "subah": "morning", "savere": "morning", "सुबह": "morning",
                "afternoon": "afternoon", "dopahar": "afternoon", "दोपहर": "afternoon",
                "evening": "evening", "shaam": "evening", "शाम": "evening",
                "night": "night", "raat": "night", "रात": "night"}
MEAL_WORD = re.compile(r"\b(before|after|pehle|baad)\s+(breakfast|nashta|lunch|dinner|evening tea|chai)\b", re.I)
MEAL_OF_WORD = {"breakfast": "breakfast", "nashta": "breakfast", "lunch": "lunch", "dinner": "dinner",
                "evening tea": "evening tea", "chai": "evening tea"}
WHEN_OF_WORD = {"before": "before", "pehle": "before", "after": "after", "baad": "after"}
YES_WORDS = {"yes", "haan", "ha", "right", "sahi", "theek", "correct", "ok", "okay", "yes right"}
ONE_OFF = re.compile(r"\bin\s+\d+\s+(?:minutes?|mins?|hours?)\b|\b\d+\s+minutes?\s+baad\b|\btomorrow\b"
                     r"|\bkal\b|\bin an hour\b", re.I)
MED_NAME_WORDS = re.compile(r"\b(?:medicines?|dawai|dawaiyan|dawa|goli|goliyan|tablets?|pills?|reminder)\b", re.I)
ADD_START = re.compile(r"(?:add|set)\s+(?:a\s+|an\s+)?(?:medicine|dawai)(?:\s+reminder)?(?P<rest>(?:\s+.+)?)", re.I)
YAAD_START = re.compile(r"(?:(?P<who>.+?)\s+(?:ki|ka)\s+)?(?:meri|mera|my)?\s*(?:dawai|dawaiyan|medicines?)\s+yaad\s+"
                        r"(?:rakho|rakhna|rakhiye|dilao)(?P<rest>(?:\s+.+)?)", re.I)
TAKE_START = re.compile(r"remind me to take\s+(?P<rest>.+)", re.I)
WHEN_WORDS = re.compile(r"\d|abhi|nahi|not taken|skip|baje|बजे|अभी|नहीं", re.I)
WHEN_WINDOW = 120                                # the missed-dose time answer counts this long after it was asked
FOLLOW_Q = "Shall I follow up after each reminder, or only if you miss it?"

NAME_Q = "Please tell me the name of the medicine and what you take it for."
REASON_Q = "What is it for? Say skip to leave it out."
TIME_Q = "What time should I remind you? For example 9 am, or 9 am and 9 pm."


def _join(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _follow_text(follow):
    return "follow up only if you miss it" if follow == "missed" else "follow up after each reminder"


def _readback(change):
    who = change.person or "you"
    for_reason = f" for {change.reason}" if change.reason else ""
    labels = change.labels or tuple(_hm(*map(int, t.split(":"))) for t in change.times)
    return (f"Add {change.medicine} for {who} at {_join(labels)}{for_reason}, {_follow_text(change.follow)}? "
            f"Yes or no. {ALARM}")


def _meal_slot(part, count, when, meal):
    clock = SCHEDULE[(when, meal)]
    said = (f"{part} {count}, " if count else "") + f"{when} {meal}"
    return (clock, f"{said}, {_hm(*map(int, clock.split(':')))}", True)


def _slots_from(text):
    """(slots, pending, bad) for the words of a time answer: exact clock times, approximate parts (morning, night,
    ...) with an explicit meal ("after breakfast") or waiting for one, and counts ("morning 1", "1-0-1")."""
    clean = _clean(text).casefold()
    found = _split(clean)
    if found[2]:
        return [(t, _hm(*map(int, t.split(":"))), False) for t in found[2]], [], found[3]
    triple = re.fullmatch(r"(\d)\s*-\s*(\d)\s*-\s*(\d)", clean)
    if triple:
        parts = [("morning", triple.group(1)), ("afternoon", triple.group(2)), ("night", triple.group(3))]
    else:
        parts = []
        for match in PART_WORD.finditer(clean):
            word = (match.group(1) or match.group(3) or "").casefold()
            parts.append((PART_OF_WORD[word], match.group(2) or match.group(4)))
    meals = [(match.group(1), MEAL_OF_WORD[match.group(2)]) for match in MEAL_WORD.finditer(clean)]
    slots, pending = [], []
    for index, (part, count) in enumerate(parts):
        if count == "0":
            continue                                        # "1-0-1": no afternoon dose
        if index < len(meals):
            when, meal = meals[index]
            slots.append(_meal_slot(part, count, WHEN_OF_WORD[when], meal))
        else:
            pending.append((part, count))
    return slots, pending, False


def _advance(intake):
    """The next question of a registration, or the read-back (Yes or No) when every part is known."""
    if intake.name is None:
        return Reply(NAME_Q, wait=replace(intake, step="name"))
    if intake.reason is None:
        return Reply(REASON_Q, wait=replace(intake, step="reason"))
    if intake.pending:
        part, _count = intake.pending[0]
        return Reply(f"Before or after {MEAL_OF_PART[part]}?", wait=replace(intake, step="meal"))
    if not intake.slots:
        return Reply(TIME_Q, wait=replace(intake, step="time"))
    if any(approx for _t, _l, approx in intake.slots) and not intake.confirmed:
        return Reply(confirm_text(intake), wait=replace(intake, step="confirm"))
    if intake.follow is None:
        return Reply(FOLLOW_Q, wait=replace(intake, step="follow"))
    change = Change(intake.kind, intake.person, intake.name, intake.times, intake.reason, intake.follow,
                    tuple(label for _t, label, _approx in intake.slots))
    return Reply(_readback(change), confirm=change)


def confirm_text(intake):
    clocks = _join(_hm(*map(int, t.split(":"))) for t in intake.times)
    return f"I'll remind at {clocks}. Is that right, or tell me another time?"


def answer(intake, text, now=None):
    """The answer to a registration question: "cancel" or "no" drops it; anything else answers the question asked."""
    word = _clean(text).casefold()
    if word in ("cancel", "no"):
        return Reply("Not added.")
    if intake.step == "name":
        name = _clean(text)
        return _advance(replace(intake, name=name)) if name else Reply(NAME_Q, wait=intake)
    if intake.step == "reason":
        return _advance(replace(intake, reason="" if word == "skip" else _clean(text)))
    if intake.step == "meal":
        when = re.search(r"\b(before|after|pehle|baad)\b", word)
        if when is None:
            return Reply(f"Before or after {MEAL_OF_PART[intake.pending[0][0]]}?", wait=intake)
        part, count = intake.pending[0]
        slot = _meal_slot(part, count, WHEN_OF_WORD[when.group(1)], MEAL_OF_PART[part])
        return _advance(replace(intake, slots=intake.slots + (slot,), pending=intake.pending[1:]))
    if intake.step == "confirm":
        if word in YES_WORDS:
            return _advance(replace(intake, confirmed=True))
        slots, pending, _bad = _slots_from(text)           # a said time replaces the confirmed one
        if slots or pending:
            return _advance(replace(intake, slots=tuple(slots), pending=tuple(pending), confirmed=False))
        return Reply(confirm_text(intake), wait=intake)
    if intake.step == "follow":
        return _advance(replace(intake, follow="missed" if "miss" in word else "each"))
    slots, pending, _bad = _slots_from(text)                # the time step
    if slots or pending:
        return _advance(replace(intake, slots=tuple(slots), pending=tuple(pending), confirmed=False))
    return Reply(TIME_Q, wait=replace(intake, step="time"))


def trigger_intake(rest, who=None):
    """The registration a trigger sentence starts: the name (medicine words removed), the reason, the exact times."""
    name, for_who, times, bad, reason = _split(rest or "")
    name = " ".join(MED_NAME_WORDS.sub(" ", name).split())
    slots = () if bad else tuple((t, _hm(*map(int, t.split(":"))), False) for t in times)
    person = _name(for_who) if for_who else (who if who is not None else OWNER)
    return Intake("add", person, name or None, reason or None, "", slots)


def intake_from_change(change):
    slots = tuple((t, _hm(*map(int, t.split(":"))), False) for t in change.times)
    return Intake("add", change.person, change.medicine or None, change.reason or None, "", slots)


def start(raw):
    """The Reply that starts a registration (an add form, or a trigger sentence), or None. Reads no file."""
    if ONE_OFF.search(raw):
        return None                                   # "in 20 minutes", "tomorrow": an ordinary reminder
    clean = _clean(raw)
    match = YAAD_START.fullmatch(clean)                # before the add forms: "meri dawai" + "yaad rakho" is no name
    if match:
        return _advance(trigger_intake(match.group("rest"), _name(match.group("who")) if match.group("who") else None))
    request = _parse_request(raw)
    if request is not None and request[0] == "add":
        return _advance(intake_from_change(request[1]))
    if request is not None and request[0] == "add_bad":
        return Reply(REFUSED)
    match = ADD_START.fullmatch(clean)
    if match:
        return _advance(trigger_intake(match.group("rest")))
    match = TAKE_START.fullmatch(clean)
    if match and (MED_WORD.search(match.group("rest")) or TABLET.search(match.group("rest"))):
        return _advance(trigger_intake(match.group("rest")))
    return None


def is_echo(text, spoken):
    """True when a talk-over is made of the words of the question Friday said (her own voice heard back)."""
    heard = _clean(text).casefold().split()
    said = set(_clean(spoken).casefold().split())
    return len(heard) >= 2 and bool(said) and set(heard) <= said


def ends_wait(text):
    """True when a sentence after a registration question is not the answer: a command, a reminder, a question, or more
    than eight words. "skip", "cancel" and "no" are always answers to it."""
    word = _clean(text).casefold()
    if word in ("skip", "cancel", "no"):
        return False
    return bool(is_request(text) or REMIND.search(text or "") or (text or "").strip().endswith("?")
                or len(word.split()) > 8)


def confirm(change, now=None):
    """Stores a change the user said yes to, and returns the reply."""
    now = time.time() if now is None else now
    with _lock:
        data = load()
        key = _key(change.person)
        who = change.person or "you"
        if change.kind == "stop":
            found = [med for med in data["medicines"] if med["person"] == key and med["active"]
                     and med["name"].casefold() == change.medicine.casefold()]
            if not found:
                return f"I don't have {change.medicine} for {who}."
            for med in found:
                med["active"] = False
                data["doses"] = [dose for dose in data["doses"]
                                 if not (dose["medicine"] == med["id"] and dose["state"] == "open"
                                         and dose["due"] > now)]
            save(data, now)
            return f"Stopped {change.medicine} for {who}."
        same = [med for med in data["medicines"] if med["person"] == key and med["active"]
                and med["name"].casefold() == change.medicine.casefold()]
        if same:
            same[0]["times"] = list(change.times)
            same[0]["added"] = now
            same[0]["reason"] = change.reason
            same[0]["follow"] = change.follow
            same[0]["labels"] = list(change.labels)
        else:
            data["medicines"].append({"id": uuid.uuid4().hex, "person": key, "who": change.person,
                                      "name": change.medicine, "times": list(change.times), "added": now,
                                      "active": True, "reason": change.reason, "follow": change.follow,
                                      "labels": list(change.labels)})
        text = f"Added {change.medicine} for {who} at {_times_text(change.times)}."
        if key != OWNER and key not in data["noted"]:
            data["noted"].append(key)
            text += f" {change.person}, your medicine records are kept here, and you can ask for your own."
        save(data, now)
        return text


GENERIC_NAME = re.compile(r"\b(?:medicines?|dawai|dawaiyan|dawa|goli|goliyan|tablets?|pills?)\b|दवा|गोली|टैबलेट",
                          re.I)


def names_medicine(text):
    """True when a sentence names a medicine: a medicine word, or a stored medicine's name. Never raises; a damaged
    file leaves only the medicine words."""
    raw = text or ""
    if GENERIC_NAME.search(raw):
        return True
    try:
        names = {med["name"].casefold() for med in load()["medicines"] if med["name"]}
    except Exception:
        return False
    low = _clean(raw).casefold()
    return any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", low) for name in names)


def handle(text, now, spoken_over=False):
    """The Reply for a medicine sentence, or None when the text is not one. spoken_over: the turn arrived while Friday
    was speaking, so an answer records nothing and returns None."""
    raw = text or ""
    if spoken_over and (is_answer(raw) or WHEN_WORDS.search(raw)):
        return None                                   # her own question heard back: nothing recorded
    when = _when_answer(raw, now)
    if when is not None:
        return when
    begun = None if spoken_over else start(raw)
    if begun is not None:
        return begun
    if REMIND.search(raw):
        return None
    answer = _answer_parts(raw)
    if answer is not None:
        if spoken_over:
            return None
        name, kind, bare = answer
        with _lock:
            data = load()
            changed = _sync(data, now)
            reply, applied = _apply_answer(data, now, name, kind, bare)
            if changed or applied:
                save(data, now)
        return reply
    request = _parse_request(raw)
    if request is None:
        return Reply(f"{ADVICE} {FORMS}") if _is_medicine_talk(raw) else None
    with _lock:
        data = load()
        changed = _sync(data, now)
        reply = _reply_for(data, request, now)
        if changed:
            save(data, now)
    return reply
