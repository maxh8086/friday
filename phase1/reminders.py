"""
Reminders and timers: "remind me to call the bank in 20 minutes", "remind me to join at 5 pm", "set a timer for
10 minutes", "what are my reminders", "cancel the timer". Hindi and Hinglish "N minute baad ... yaad dilana" too.

No model, no internet, no account. Only the HUD server writes the file (data/reminders.json), so two programs
cannot overwrite each other. Every parse takes an explicit "now", so the tests need no clock.

handle(text, now) returns the reply to a reminder request, or None when the text is not one.
due(now) lists the reminders that are due; remove(ids) takes them off the list once they are announced.

When Google allows it, reminders are also copied to a secondary calendar named Friday (calendar_sync.py), so every PC
signed in to the same account says them. Announcing a reminder keeps its event (other PCs still need it), and
cancelling one queues its event for deletion. The state of that copy is in calendar_state.py.
"""

import json
import logging
import os
import re
import threading
import time
import base64
import uuid
from dataclasses import dataclass
from datetime import datetime, time as dtime, timedelta
from pathlib import Path

import router
import google_auth
import calendar_state
import hindi_replies

HERE = Path(__file__).parent
PATH = HERE / "data" / "reminders.json"
LATE_SECONDS = 120            # a reminder more than this late is said as "You missed ..."
TIMER_TEXT = "timer"
PASSED = "That time has passed, so I didn't set it."

log = logging.getLogger("friday")
_lock = threading.RLock()

FORMS = ("Try: 'remind me to call the bank in 20 minutes', 'remind me to join the call at 5 pm', "
         "'set a timer for 10 minutes', 'what are my reminders', or 'cancel the timer'.")

# ---------------------------------------------------------------------------
# Spoken numbers and durations (English)
# ---------------------------------------------------------------------------
NUMW = ("zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
        "sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety")
NUM = rf"(?:\d+(?:\.\d+)?|(?:{NUMW})(?:[\s-]+(?:{NUMW}))?)"
DUR = (rf"(?:(?:(?:an?|{NUM})\s+)(?:hours?|hrs?|minutes?|mins?)"
       rf"(?:\s+and\s+(?:an?\s+)?(?:half|{NUM}\s*(?:minutes?|mins?)))?"
       rf"|half\s+an?\s+hour)")
DUR_FULL = re.compile(DUR, re.I)
REL = re.compile(rf"\bin\s+(?P<dur>{DUR})\b", re.I)
CLOCK = rf"(?:{NUM}(?::\d{{2}})?(?:\s*(?:am|pm))?|noon|midnight)"
ABS = re.compile(rf"(?:\b(?P<day0>today|tomorrow)\s+)?\bat\s+(?P<clock>{CLOCK})\b"
                 rf"(?:\s+(?P<day1>today|tomorrow)\b)?", re.I)

PREFIX = re.compile(r"^(?:(?:hey|ok|okay)\s+)?(?:friday[,.!]?\s+)?(?:(?:please|can you|could you|would you)\s+)*",
                    re.I)
IN_FRONT = re.compile(rf"^(in\s+(?:{DUR}))\s+(remind me\b.*)$", re.I)
REMIND = re.compile(r"^(?:remind me|(?:set|add|create) (?:an? )?reminder)\b\s*(?:(?:to|about|for)\s+)?", re.I)
TIMER_A = re.compile(r"^(?:set|start) (?:(?:a|an|another) )?timer (?:for )?(?P<d>.+)$", re.I)
TIMER_B = re.compile(rf"^(?:set|start) (?:(?:a|an|another) )?(?P<d>{DUR}) timer$", re.I)

# List and cancel requests are matched whole, so a question that only mentions reminders stays ordinary chat.
THINGS = r"(?:reminders?|timers?)"
LIST = re.compile(rf"^(?:(?:what are|what's|whats|list|show|read|tell)(?: me)?(?: out)?(?: my| the| all my| all the| all)? {THINGS}"
                  rf"|do i have (?:any )?{THINGS}|any {THINGS}|what {THINGS} do i have)(?: set| running| today| left)?$", re.I)
STOP = r"(?:cancel|delete|remove|stop|clear|turn off)"
CANCEL_ALL = re.compile(rf"^{STOP} (?:all|every)(?: of)?(?: my| the)? {THINGS}(?: and {THINGS})?$", re.I)
CANCEL = re.compile(rf"^{STOP} (?:the |my |a |an )?(?P<kind>{THINGS})(?:\s+(?:to|about|for))?(?P<rest>(?:\s.*)?)$", re.I)
CANCEL_NAMED = re.compile(rf"^{STOP} (?:the |my )?(?P<rest>.+?) (?P<kind>{THINGS})$", re.I)
TIMER_BARE = re.compile(r"^(?:set|start) (?:(?:a|an|another) )?timer$", re.I)     # no duration: refused
# A command for an alarm or a Hindi timer: not offered, so it is refused here and never answered by a model.
OTHER_COMMAND = re.compile(r"^set (?:an? )?(?:.+ )?alarm\b|^wake me(?: up)?\b.*\b(?:at|in)\b"
                           r"|(?:timer|टाइमर|alarm|अलार्म)\s*(?:लगा|laga)", re.I)
HINDI_COMMAND = re.compile(r"याद\s*दिला|yaad\s+dil(?:a\s+dena|ana|ao)", re.I)
# "remind me what we talked about" asks a question; it is a reminder only when it names a time.
QUESTION = re.compile(r"^remind me (?:what|who|where|how|why|which|again|of)\b", re.I)

# ---------------------------------------------------------------------------
# Hindi and Hinglish "after a while" forms
# ---------------------------------------------------------------------------
HI_NUM = {"एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "पांच": 5, "छह": 6, "छः": 6, "सात": 7, "आठ": 8,
          "नौ": 9, "दस": 10, "पंद्रह": 15, "बीस": 20, "तीस": 30, "आधे": 0.5, "आधा": 0.5,
          "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5, "chhah": 6, "chhe": 6, "saat": 7, "aath": 8,
          "nau": 9, "das": 10, "pandrah": 15, "bees": 20, "tees": 30, "aadhe": 0.5, "aadha": 0.5}
HI_WORDS = "|".join(sorted((re.escape(w) for w in HI_NUM), key=len, reverse=True))
HI_TIME = re.compile(rf"(?<!\S)(?P<num>\d+(?:\.\d+)?|{HI_WORDS})\s*"
                     r"(?P<unit>मिनट|minutes?|mins?|घंटे|घंटा|ghante|ghanta|hours?|hrs?)\s+(?:बाद|baad)(?!\S)", re.I)
HOUR_UNITS = {"घंटे", "घंटा", "ghante", "ghanta", "hour", "hours", "hr", "hrs"}
HI_CMD = re.compile(r"याद\s*दिला(?:\s*देना|ना|ओ)?|yaad\s+dil(?:a\s+dena|ana|ao)|remind me( to)?", re.I)
HI_FILLER = re.compile(r"(?<!\S)(?:मुझे|mujhe|mujhko|के लिए|ke liye)(?!\S)", re.I)


class _Refused(Exception):
    """The request names no usable time, or none at all."""


class _Past(Exception):
    """The request names a time that has already gone."""


# ---------------------------------------------------------------------------
# Storage (one writer: the HUD server)
# ---------------------------------------------------------------------------
def _load():
    """The saved reminders. A file that cannot be read is set aside, logged, and an empty list is used."""
    with _lock:
        path = PATH
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, list):
                raise ValueError("the file does not hold a list")
            return [item for item in data if isinstance(item, dict) and "id" in item and "due" in item]
        except (OSError, ValueError) as error:
            aside = path.with_name(f"{path.stem}.damaged-{int(time.time())}{path.suffix}")
            try:
                os.replace(path, aside)
            except OSError:
                pass
            log.error("Reminders file could not be read, set aside as %s: %s", aside.name, error)
            return []


def _save(items):
    with _lock:
        PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = PATH.with_name(PATH.name + ".tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, PATH)


def due(now=None):
    """The reminders due by now, earliest first. Reading them does not remove them."""
    now = time.time() if now is None else now
    with _lock:
        return sorted((i for i in _load() if i["due"] <= now), key=lambda i: i["due"])


def remove(ids):
    """Take the announced reminders off the list. Their calendar events stay (other PCs still say them).
    The 'done' record is written under the same lock as the save, so a sync never sees the item gone and not done."""
    ids = set(ids)
    with _lock:
        items = _load()
        gone = [i for i in items if i["id"] in ids]
        _save([i for i in items if i["id"] not in ids])
        names = [i for i in gone if i["text"] != TIMER_TEXT]
        if names and calendar_state.in_use(names):
            calendar_state.update(lambda state: state["done"].update({i["id"]: i["due"] for i in names}))


def _queue_delete(gone):
    """A cancelled reminder's calendar event is deleted by the next calendar sync, when a calendar is in use."""
    names = [i for i in gone if i["text"] != TIMER_TEXT]
    with _lock:
        if names and calendar_state.in_use(names):
            calendar_state.update(lambda state: state["delete"].extend(
                i["id"] for i in names if i["id"] not in state["delete"]))


def _add(text, due_ts, private=None):
    with _lock:
        items = _load()
        item = {"id": uuid.uuid4().hex, "text": text, "due": int(round(due_ts)), "created": int(time.time())}
        if private:
            # a detail for the screen only (a mail's sender and subject): encrypted for this user, never spoken
            item["private"] = base64.b64encode(google_auth.protect(private.encode("utf-8"))).decode("ascii")
        items.append(item)
        _save(items)


def add(text, due, private=None):
    """A reminder for a due time (a timestamp). private is an optional detail, kept encrypted and shown on screen."""
    _add(text, due, private)


def _private_text(item):
    """The encrypted detail of a reminder, or "" when it has none or it cannot be read."""
    blob = item.get("private")
    if not isinstance(blob, str) or not blob:
        return ""
    try:
        return google_auth.unprotect(base64.b64decode(blob)).decode("utf-8")
    except (ValueError, UnicodeDecodeError, google_auth.GoogleError):
        return ""


# ---------------------------------------------------------------------------
# Times
# ---------------------------------------------------------------------------
def _clock_full(dt):
    """5:00 pm, 12:20 pm"""
    return dt.strftime("%I:%M %p").lstrip("0").lower()


def _clock_short(dt):
    """3 pm, 3:05 pm"""
    hour = dt.hour % 12 or 12
    ampm = "am" if dt.hour < 12 else "pm"
    return f"{hour} {ampm}" if dt.minute == 0 else f"{hour}:{dt.minute:02d} {ampm}"


def _day_word(dt, now_dt):
    if dt.date() == now_dt.date():
        return "today"
    if dt.date() == now_dt.date() + timedelta(days=1):
        return "tomorrow"
    return f"on {dt:%a %d %b}"


def _resolve_clock(clock, day, now_dt):
    """The next time the clock shows: explicit times (am/pm, 24-hour, 'today') are not moved to tomorrow."""
    c = router.words_to_digits(clock.lower()).strip()
    minute = 0
    if c == "noon":
        hours, explicit = [12], False
    elif c == "midnight":
        hours, explicit = [0], False
    else:
        m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", c)
        if not m:
            raise _Refused
        hour, minute, ampm = int(m.group(1)), int(m.group(2) or 0), m.group(3)
        if minute > 59:
            raise _Refused
        if ampm:
            if not 1 <= hour <= 12:
                raise _Refused
            hours, explicit = [hour % 12 + (12 if ampm == "pm" else 0)], True
        elif hour > 23:
            raise _Refused
        elif hour >= 13 or hour == 0 or day == "today":
            hours, explicit = [hour], True
        else:
            hours, explicit = sorted({hour % 12, hour % 12 + 12}), False
    base = now_dt.date()
    if day == "tomorrow":
        return min(datetime.combine(base + timedelta(days=1), dtime(h, minute)) for h in hours)
    future = [datetime.combine(base, dtime(h, minute)) for h in hours]
    future = [t for t in future if t > now_dt]
    if future:
        return min(future)
    if explicit or day == "today":
        raise _Past
    return min(datetime.combine(base + timedelta(days=1), dtime(h, minute)) for h in hours)


def _dur_minutes(text):
    d = text.lower().strip()
    if re.fullmatch(r"half\s+an?\s+hour", d):
        return 30
    d = re.sub(r"(?<![a-z])an?\s+(?=(?:hours?|hrs?|minutes?|mins?)\b)", "1 ", d)
    return router.parse_minutes(router.words_to_digits(d))


def _task_text(text):
    t = re.sub(r"\s+", " ", text).strip()
    t = re.sub(r"^(?:to|about|for)\s+", "", t, flags=re.I).strip()
    return t or "reminder"


# ---------------------------------------------------------------------------
# A reminder read from a local model's words and time (stored only after a yes)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Draft:
    """A new reminder, read but not stored: it is stored only by confirm(), after a yes. hindi: the request was Hindi."""
    text: str
    due: float
    hindi: bool = False


class Unread(str):
    """The refusal for a new reminder the fixed rules cannot read (the picker may still read it)."""


MAX_AHEAD = 365 * 24 * 60                    # minutes; a reminder further ahead is refused
DRAFT_WHEN = re.compile(rf"(?:in\s+(?P<dur>{DUR})|(?:(?P<day>today|tomorrow|tonight)\s+)?at\s+(?P<clock>{CLOCK}))", re.I)
NUM_TOKEN = re.compile(r"\d")
DO_NUM = {"do", "das"}                       # Latin "2" and "10": a number only before a time unit
DO_NEXT = {"baje", "bje", "minute", "minutes", "ghante", "ghanta"}
NUM_WORDS = (set(NUMW.split("|")) | {w for w in HI_NUM if w not in DO_NUM}
             | set("dedh dhai sava paune gyarah baarah barah डेढ़ ढाई सवा पौने ग्यारह बारह".split())
             | {"noon", "midnight"})
WORD_EDGES = " \t\n.,!?;:\"'()[]{}\u0964\u0965\u2019"


def _words(s):
    """The words of a sentence, casefolded; a Devanagari word keeps its vowel marks."""
    return [w for w in (t.strip(WORD_EDGES) for t in s.casefold().split()) if w]


VERB_ENDS = ("ना", "ने")                     # Devanagari verb endings (the infinitive and its oblique form)


def _verb_stem(w):
    """The word without its verb ending: ना/ने, or na/ne on a Latin word of 4 letters or more; None otherwise."""
    if len(w) > 2 and w.endswith(VERB_ENDS):
        return w[:-2]
    if len(w) >= 4 and w.isascii() and w.isalpha() and w.endswith(("na", "ne")):
        return w[:-2]
    return None


def _said_word(w, said_words):
    """True when the word is said, or said with only a verb ending different (दवा खाना / खाने, bhejna / bhejne)."""
    if w in said_words:
        return True
    stem = _verb_stem(w)
    return stem is not None and any(_verb_stem(s) == stem for s in said_words)


def _draft_clock(clock, day, now_dt):
    """draft_from's clock: 'tonight' (pm for 5 to 11, midnight for 12, early morning for 1 to 4) and a passed
    am/pm clock with no day word, which is tomorrow. Other clocks use _resolve_clock, as the fixed rules do."""
    c = router.words_to_digits(clock.lower()).strip()
    base = now_dt.date()
    if day != "tonight":
        try:
            return _resolve_clock(clock, day, now_dt)
        except _Past:
            if day is None and re.search(r"(?:am|pm)$", c):
                return _resolve_clock(clock, "tomorrow", now_dt)
            raise
    next_midnight = datetime.combine(base + timedelta(days=1), dtime(0, 0))
    if c == "midnight":
        return next_midnight
    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", c)
    if not m:
        raise _Refused
    hour, minute, ampm = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if minute > 59:
        raise _Refused
    if ampm:
        if not 1 <= hour <= 12:
            raise _Refused
        t = datetime.combine(base, dtime(hour % 12 + (12 if ampm == "pm" else 0), minute))
        if t <= now_dt:
            raise _Past
        return t
    if hour == 12 and minute == 0:
        return next_midnight
    if hour == 0 or hour > 23 or (hour == 12 and minute):
        raise _Refused
    if 5 <= hour <= 11:
        t = datetime.combine(base, dtime(hour + 12, minute))
        if t <= now_dt:
            raise _Past
        return t
    if 1 <= hour <= 4:                       # the coming early morning: today only if said before 5 am
        t = datetime.combine(base, dtime(hour, minute))
        if now_dt.hour >= 5 or t <= now_dt:
            t += timedelta(days=1)
        return t
    t = datetime.combine(base, dtime(hour, minute))   # 13 to 23 on the 24-hour clock
    if t <= now_dt:
        raise _Past
    return t


def _said_a_number(words):
    for i, w in enumerate(words):
        if NUM_TOKEN.search(w) or w in NUM_WORDS:
            return True
        if w in DO_NUM and i + 1 < len(words) and words[i + 1] in DO_NEXT:
            return True
    return False


def draft_from(what, when, said, now=None):
    """A Draft for a reminder the local model read, or None when it cannot be trusted. Pure: stores nothing.
    `when` must be "in N minutes|hours" or "[today |tomorrow ]at CLOCK"; `said` (the user's words) must hold a
    number, and every word of `what` must be in `said`."""
    now_ts = time.time() if now is None else now
    now_dt = datetime.fromtimestamp(now_ts)
    m = DRAFT_WHEN.fullmatch(when.strip())
    if not m:
        return None
    try:
        if m.group("dur"):
            minutes = _dur_minutes(m.group("dur"))
            if not minutes or minutes <= 0 or minutes > MAX_AHEAD:
                return None
            due_ts = now_ts + minutes * 60
        else:
            day = (m.group("day") or "").lower() or None
            due_ts = _draft_clock(m.group("clock"), day, now_dt).timestamp()
    except (_Refused, _Past):
        return None
    if due_ts <= now_ts or due_ts - now_ts > MAX_AHEAD * 60:
        return None
    said_words = _words(said)
    if not _said_a_number(said_words):
        return None
    cleaned = HI_FILLER.sub(" ", HI_CMD.sub(" ", what))
    task = _task_text(cleaned) if cleaned.strip() else "reminder"
    if task != "reminder" and not all(_said_word(w, said_words) for w in _words(task)):
        return None
    return Draft(task, due_ts)


# ---------------------------------------------------------------------------
# Replies
# ---------------------------------------------------------------------------
def _store(text, due_ts, now_dt, hindi=False):
    _add(text, due_ts)
    dt = datetime.fromtimestamp(int(round(due_ts)))
    when = f"{_clock_full(dt)} {_day_word(dt, now_dt)}"
    if text == TIMER_TEXT:
        return f"Timer set. It goes off at {when}."
    if text == "reminder":
        return f"I'll remind you at {when}."
    if hindi:                                  # the words are Hindi, so "remind you to chai" would not read
        return f"Reminder set for {when}: {text}."
    return f"I'll remind you to {text} at {when}."


def _set_english(body, now_ts, now_dt):
    found = [(m.start(), m.end(), "rel", m) for m in REL.finditer(body)]
    found += [(m.start(), m.end(), "abs", m) for m in ABS.finditer(body)]
    if not found:
        raise _Refused
    start, end, kind, m = max(found, key=lambda f: f[0])     # the last time expression is the time
    if kind == "rel":
        minutes = _dur_minutes(m.group("dur"))
        if not minutes or minutes <= 0:
            raise _Refused
        due_ts = now_ts + minutes * 60
    else:
        day = (m.group("day0") or m.group("day1") or "").lower() or None
        due_ts = _resolve_clock(m.group("clock"), day, now_dt).timestamp()
    return Draft(_task_text(body[:start] + " " + body[end:]), due_ts)


def _set_hindi(text, now_ts, now_dt):
    m = HI_TIME.search(text)
    num = m.group("num").lower()
    if num in HI_NUM:
        value = HI_NUM[num]
    elif re.fullmatch(r"\d+(?:\.\d+)?", num):
        value = float(num)
    else:
        raise _Refused
    minutes = value * (60 if m.group("unit").lower() in HOUR_UNITS else 1)
    if minutes <= 0:
        raise _Refused
    task = text[:m.start()] + " " + text[m.end():]
    task = HI_FILLER.sub(" ", HI_CMD.sub(" ", task))
    return Draft(_task_text(task), now_ts + minutes * 60, hindi=True)


def _timer_minutes(text):
    if not DUR_FULL.fullmatch(text.strip()):
        raise _Refused
    minutes = _dur_minutes(text)
    if not minutes or minutes <= 0:
        raise _Refused
    return minutes


def _list(now_dt, hindi=False):
    items = sorted(_load(), key=lambda i: i["due"])
    if not items:
        return hindi_replies.reminders_none() if hindi else "You have no reminders or timers."
    parts = []
    for item in items:
        dt = datetime.fromtimestamp(item["due"])
        if hindi:
            day = {"today": "आज", "tomorrow": "कल"}.get(_day_word(dt, now_dt), _day_word(dt, now_dt).removeprefix("on "))
            parts.append(f"{item['text']}, {day} {_clock_full(dt)} बजे")
            continue
        parts.append(f"{item['text']} at {_clock_full(dt)} {_day_word(dt, now_dt)}")
    if hindi:
        return hindi_replies.reminders_list(len(items), parts)
    return f"You have {len(items)}: " + "; ".join(parts) + "."


def listing(now=None, hindi=False):
    """The reply to "list reminders" (the saved reminders and timers), the same text the fixed command gives.
    hindi=True gives the Hindi text."""
    now_ts = time.time() if now is None else now
    with _lock:
        return _list(datetime.fromtimestamp(now_ts), hindi)


def _cancel_all():
    items = _load()
    if not items:
        return "You have no reminders or timers to cancel."
    _save([])
    _queue_delete(items)
    return f"Cancelled all {len(items)} reminders and timers."


def _cancel(kind, rest):
    items = _load()
    if kind.startswith("timer"):
        matches = [i for i in items if i["text"] == TIMER_TEXT]
        if not matches:
            return "I don't have a timer running."
        if len(matches) > 1:
            return "Several timers are running, so nothing was cancelled. Say 'cancel all reminders' to stop them."
    else:
        words = set(rest.lower().split())
        matches = [i for i in items if i["text"] != TIMER_TEXT and words <= set(i["text"].lower().split())]
        if not matches:
            return "I don't have a reminder like that."
        if len(matches) > 1:
            names = "; ".join(i["text"] for i in matches)
            return (f"Several reminders match: {names}. Nothing was cancelled. "
                    "Say more of the words so only one matches.")
    gone = matches[0]
    _save([i for i in items if i["id"] != gone["id"]])
    _queue_delete([gone])
    if gone["text"] == TIMER_TEXT:
        return "Cancelled the timer."
    return f"Cancelled the reminder to {gone['text']}."


TRAILING = re.compile(r"((?:minutes?|mins?|hours?|hrs?|am|pm|timers?|reminders?|\d))(?:\s+(?:please|for me|thanks))+$", re.I)


def _tidy(text):
    s = (text or "").replace("’", "'").strip()
    s = re.sub(r"(?<![A-Za-z])([ap])\.\s?m\.?", r"\1m", s, flags=re.I)     # a.m. / p.m.
    s = re.sub(r"[?!.,;]+$", "", s).strip()
    s = PREFIX.sub("", s).strip()
    s = re.sub(r"^i (?:want|need) you to ", "", s, flags=re.I)
    s = re.sub(r"^i (?:want|need) (?=an? (?:reminder|timer)\b)", "set ", s, flags=re.I)
    s = TRAILING.sub(r"\1", s)
    m = IN_FRONT.match(s)
    if m:                                                                 # "in 2 hours remind me to stretch"
        s = f"{m.group(2)} {m.group(1)}"
    return re.sub(r"\s+", " ", s)


def _cancel_match(s):
    return CANCEL.match(s) or CANCEL_NAMED.match(s)


def is_request(text):
    """True for a reminder, timer, list or cancel request, in English, Hindi or Hinglish."""
    s = _tidy(text)
    if QUESTION.match(s) and not (REL.search(s) or ABS.search(s)):
        return False
    return bool(REMIND.match(s) or TIMER_A.match(s) or TIMER_B.match(s) or LIST.match(s) or CANCEL_ALL.match(s)
                or _cancel_match(s) or TIMER_BARE.match(s) or OTHER_COMMAND.search(s) or HINDI_COMMAND.search(s))


def handle(text, now=None, hindi=False):
    """The reply to a reminder request (and it is stored), or None when the text is not one. The whole parse-and-store
    runs under the list lock, so a calendar sync's write cannot be lost or undo a cancel."""
    if not is_request(text):
        return None
    with _lock:
        return _handle(text, now, hindi)


def _handle(text, now, hindi=False):
    now_ts = time.time() if now is None else now
    now_dt = datetime.fromtimestamp(now_ts)
    s = _tidy(text)
    # a new reminder (not an alarm, a timer, a list or a cancel): its refusal is Unread, so the picker may still read it
    new_reminder = not OTHER_COMMAND.search(s) and bool(REMIND.match(s) or HINDI_COMMAND.search(s) or HI_TIME.search(s))
    try:
        if LIST.match(s):
            return _list(now_dt, hindi)
        if CANCEL_ALL.match(s):
            return _cancel_all()
        if OTHER_COMMAND.search(s):
            raise _Refused
        cancel = _cancel_match(s)
        if cancel:
            return _cancel(cancel.group("kind").lower(), cancel.group("rest"))
        timer = TIMER_A.match(s) or TIMER_B.match(s)
        if timer:
            return _store(TIMER_TEXT, now_ts + _timer_minutes(timer.group("d")) * 60, now_dt)
        if HI_TIME.search(s):
            return _set_hindi(s, now_ts, now_dt)
        remind = REMIND.match(s)
        if remind:
            return _set_english(s[remind.end():], now_ts, now_dt)
        raise _Refused
    except _Refused:
        refusal = f"I couldn't set that. {FORMS}"
        return Unread(refusal) if new_reminder else refusal
    except _Past:
        return f"I couldn't set that, because that time has already passed. {FORMS}"


def question(draft, hindi=False, now=None):
    """The yes or no question for a new reminder, said before anything is stored."""
    now_dt = datetime.fromtimestamp(time.time() if now is None else now)
    dt = datetime.fromtimestamp(int(round(draft.due)))
    day = _day_word(dt, now_dt)
    text = "" if draft.text == "reminder" else draft.text
    if hindi:
        return hindi_replies.reminder_question({"today": "आज", "tomorrow": "कल"}.get(day, day), _clock_full(dt), text)
    tail = f": {text}" if text else ""
    return f"Set a reminder at {_clock_full(dt)} {day}{tail}. Yes or no?"


def confirm(draft, hindi=False, now=None):
    """Stores a reminder the user said yes to, and returns the reply. A time that has passed stores nothing."""
    now_ts = time.time() if now is None else now
    if draft.due <= now_ts:
        return hindi_replies.reminder_passed() if hindi else PASSED
    now_dt = datetime.fromtimestamp(now_ts)
    if not hindi:
        return _store(draft.text, draft.due, now_dt, hindi=draft.hindi)
    dt = datetime.fromtimestamp(int(round(draft.due)))
    day = _day_word(dt, now_dt)
    _add(draft.text, draft.due)
    return hindi_replies.reminder_set({"today": "आज", "tomorrow": "कल"}.get(day, day), _clock_full(dt),
                                      "" if draft.text == "reminder" else draft.text)


def announcement(items, now=None):
    """(transcript lines, spoken text) for due reminders. A reminder more than two minutes late is said as missed."""
    now = time.time() if now is None else now
    lines, spoken = [], []
    for item in items:
        timer = item["text"] == TIMER_TEXT
        if now - item["due"] > LATE_SECONDS:
            when = _clock_short(datetime.fromtimestamp(item["due"]))
            sentence = (f"You missed your timer at {when}." if timer
                        else f"You missed a reminder at {when}: {item['text']}.")
            lines.append(sentence)
            spoken.append(sentence)
        elif item["text"] == "reminder":
            lines.append("Reminder: the time you asked for.")
            spoken.append("This is your reminder.")
        elif timer:
            lines.append("Timer is up.")
            spoken.append("Your timer is up.")
        else:
            detail = _private_text(item)
            lines.append(f"Reminder: {item['text']}" + (f": {detail}" if detail else ""))   # the screen only
            spoken.append(f"Reminder: {item['text']}.")
    return lines, " ".join(spoken)
