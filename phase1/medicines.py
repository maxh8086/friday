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

# Replies in the language of the sentence: "en" (English), "hinglish" (Hindi words in Latin script), "hi" (Devanagari).
# The English strings are the ones above; a name or a medicine is kept as typed. Times are shown as "9 am" in all three.
LANG_INDEX = {"en": 0, "hinglish": 1, "hi": 2}
DEVANAGARI = re.compile(r"[\u0900-\u097F]")
HINGLISH_WORDS = re.compile(r"\b(?:ki|ka|ke|liye|le|lun|hai|hain|li|ne|ka|kya|main|meri|mera)\b", re.I)   # 2+ of these
HINGLISH_STRONG = re.compile(r"\b(?:subah|savere|raat|shaam|dopahar|baje|kitne|nahi|mein|karo|karein|rakho|mujhe|pehle|"
                             r"baad|haan|bhool|kaise|lun)\b", re.I)   # one of these is enough
T = {
    "advice": (ADVICE, "Main dawai sirf yaad dilati aur record karti hoon. Dawai ya dose ke baare mein doctor ya "
               "pharmacist se poochhein.", "मैं दवा केवल याद दिलाती और दर्ज करती हूँ। दवा या खुराक के बारे में डॉक्टर या "
               "फ़ार्मासिस्ट से पूछें।"),
    "alarm": (ALARM, "Main sirf tab yaad dila sakti hoon jab yeh computer chalu ho. Zaroori ho to phone mein bhi alarm "
              "laga lein.", "मैं केवल तब याद दिला सकती हूँ जब यह कंप्यूटर चालू हो। ज़रूरी हो तो फ़ोन में भी अलार्म लगा लें।"),
    "name_q": ("Please tell me the name of the medicine and what you take it for.", "Dawai ka naam batayein, aur woh kis liye lete hain.",
               "कृपया दवा का नाम बताएँ और वह किस लिए ली जाती है।"),
    "reason_q": ("What is it for? Say skip to leave it out.", "Kis liye hai? Chhodne ke liye 'skip' kahein.", "यह किस लिए है? छोड़ने के लिए 'skip' कहें।"),
    "time_q": ("What time should I remind you? For example 9 am, or 9 am and 9 pm.", "Kis samay yaad dilaun? Jaise 9 am, ya 9 am aur 9 pm.",
               "किस समय याद दिलाऊँ? जैसे 9 am, या 9 am और 9 pm।"),
    "follow_q": ("Shall I follow up after each reminder, or only if you miss it?", "Har reminder ke baad poochhun, ya sirf tab jab aap miss karein?",
                 "हर याद दिलाने के बाद पूछूँ, या सिर्फ़ तब जब आप छूट जाएँ?"),
    "meal_q": ("Before or after {meal}?", "{meal} se pehle ya baad mein?", "{meal} से पहले या बाद में?"),
    "confirm_time": ("I'll remind at {clocks}. Is that right, or tell me another time?",
                     "Main {clocks} par yaad dilaungi. Sahi hai, ya koi aur samay batayein?",
                     "मैं {clocks} पर याद दिलाऊँगी। सही है, या कोई और समय बताएँ?"),
    "readback": ("Add {m} {who} at {at}{reason}, {follow}{say}? Yes or no. {alarm}",
                 "Add {m} {who} at {at}{reason}, {follow}{say}? Haan ya nahi. {alarm}",
                 "{m} जोड़ूँ? {who} {at} पर{reason}, {follow}{say}? हाँ या नहीं। {alarm}"),
    "who_you": ("for you", "aapke liye", "आपके लिए"),
    "who_for": ("for {name}", "{name} ke liye", "{name} के लिए"),
    "reason_for": (" for {r}", " {r} ke liye", " {r} के लिए"),
    "follow_each": ("follow up after each reminder", "har reminder ke baad follow up", "हर याद दिलाने के बाद फ़ॉलो-अप"),
    "follow_missed": ("follow up only if you miss it", "sirf miss hone par follow up", "सिर्फ़ छूटने पर फ़ॉलो-अप"),
    "added": ("Added {m} {who} at {at}.", "{m} add ho gayi, {who} {at} par.", "{m} जोड़ दी, {who} {at} पर।"),
    "elder": ("{name}, your medicine records are kept here, and the owner can see them.",
              "{name}, aapka dawai record yahan rakha hai, aur owner ise dekh sakta hai.",
              "{name}, आपका दवा-रिकॉर्ड यहाँ रखा है, और मालिक इसे देख सकते हैं।"),
    "say_q": ("When I remind you, should I say the name, the reason, or something else? Say skip for the time of day, like 'dopahar wali dawai'.",
              "Yaad dilate waqt kya bolun: naam, wajah, ya kuch aur? 'skip' kahein to samay bolungi, jaise 'dopahar wali dawai'.",
              "याद दिलाते समय क्या बोलूँ: नाम, वजह, या कुछ और? 'skip' कहें तो समय बोलूँगी, जैसे 'दोपहर वाली दवा'।"),
    "time_of_day": ("{part} wali dawai", "{part} wali dawai", "{part} वाली दवा"),
    "time_says": ("the time of day", "samay", "समय"),
    "say_and": (", and say '{says}'", ", aur '{says}' bolun", ", और '{says}' बोलूँ"),
    "reason_item": ("{r} ki dawai", "{r} ki dawai", "{r} की दवा"),
    "and": (" aur ", " aur ", " और "),
    "stopped": ("Stopped {m} {who}.", "{m} band ho gayi, {who}.", "{m} बंद कर दी, {who}।"),
    "stop_q": ("Stop {m} {who}? Yes or no.", "{m} band karun, {who}? Haan ya nahi.", "{m} बंद करूँ, {who}? हाँ या नहीं।"),
    "dont_have": ("I don't have {m} {who}.", "Mere paas {m} {who} nahi hai.", "मेरे पास {m} {who} नहीं है।"),
    "not_added": ("Not added.", "Nahi joda.", "नहीं जोड़ा।"),
    "not_changed": ("Not changed.", "Kuch nahi badla.", "कुछ नहीं बदला।"),
    "not_noted": ("Not noted.", "Note nahi kiya.", "नोट नहीं किया।"),
    "noted_you": ("Noted. You took the medicine at {t}.", "Note kiya. Aapne dawai {t} par li.",
                  "नोट किया। आपने दवा {t} पर ली।"),
    "noted_other": ("Noted. {name} took the medicine at {t}.", "Note kiya. {name} ne dawai {t} par li.",
                    "नोट किया। {name} ने दवा {t} पर ली।"),
    "skipped": ("Okay, skipped it.", "Theek hai, chhod diya.", "ठीक है, छोड़ दिया।"),
    "later": ("Okay, I'll ask again later.", "Theek hai, baad mein phir poochhungi.", "ठीक है, बाद में फिर पूछूँगी।"),
    "stays_missed": ("Okay, it stays missed.", "Theek hai, yeh missed rahegi.", "ठीक है, यह छूटी हुई रहेगी।"),
    "nothing_for": ("Nothing is recorded for {who}.", "{who} ke liye kuch record nahi hai.",
                    "{who} के लिए कुछ दर्ज नहीं है।"),
    "none_set": ("No medicines are set up.", "Koi dawai set nahi hai.", "कोई दवा सेट नहीं है।"),
    "meds_you": ("Your medicines: {items}.", "Aapki dawaiyan: {items}.", "आपकी दवाइयाँ: {items}।"),
    "meds_other": ("{name}'s medicines: {items}.", "{name} ki dawaiyan: {items}.", "{name} की दवाइयाँ: {items}।"),
    "med_item": ("{name} at {labels}{rp}, {follow}", "{name} {labels} par{rp}, {follow}",
                 "{name} {labels} पर{rp}, {follow}"),
    "rp": (" (for {r})", " ({r} ke liye)", " ({r} के लिए)"),
    "dose_line": ("{clock} {name}: {state}.", "{clock} {name}: {state}.", "{clock} {name}: {state}।"),
    "st_taken": ("taken at {t}", "li {t} par", "{t} पर ली"),
    "st_skipped": ("skipped", "skipped", "छोड़ी"),
    "st_missed": ("missed", "missed", "छूटी"),
    "st_notyet": ("not taken yet", "abhi nahi li", "अभी नहीं ली"),
    "st_later": ("due later", "due later", "बाद में"),
    "missed_you": ("You did not confirm {m} at {t}.", "Aapne {t} par {m} confirm nahi ki.",
                   "आपने {t} पर {m} की पुष्टि नहीं की।"),
    "missed_other": ("{name} did not confirm {m} at {t}.", "{name} ne {t} par {m} confirm nahi ki.",
                     "{name} ने {t} पर {m} की पुष्टि नहीं की।"),
    "couldnt_ask": (" I couldn't ask.", " Main pooch nahi saki.", " मैं पूछ नहीं सकी।"),
    "ask": ("{name}, {m} le li?", "{name}, {m} le li?", "{name}, {m} ली?"),
    "ask_owner": ("{m} le li?", "{m} le li?", "{m} ली?"),
    "remind": ("{name}, {m} ka time ho gaya.", "{name}, {m} ka time ho gaya.", "{name}, {m} का समय हो गया।"),
    "remind_owner": ("{m} ka time ho gaya.", "{m} ka time ho gaya.", "{m} का समय हो गया।"),
    "when": ("{name}, {m} kitne baje li?", "{name}, {m} kitne baje li?", "{name}, {m} कितने बजे ली?"),
    "when_owner": ("{m} kitne baje li?", "{m} kitne baje li?", "{m} कितने बजे ली?"),
    "refused": ("I couldn't set that. Give a time with am, pm, subah or raat. " + FORMS,
                "Main yeh set nahi kar saki. Samay am, pm, subah ya raat ke saath batayein. " + FORMS,
                "मैं यह सेट नहीं कर सकी। समय am, pm, subah या raat के साथ बताएँ। " + FORMS),
    "unreadable": (UNREADABLE, "Main dawai wali file nahi padh saki.", "मैं दवाई वाली फ़ाइल नहीं पढ़ सकी।"),
    "forms": (FORMS, FORMS, FORMS),
}
MEALS = {"breakfast": ("breakfast", "nashta", "नाश्ता"), "lunch": ("lunch", "lunch", "दोपहर का खाना"),
         "evening tea": ("evening tea", "evening tea", "शाम की चाय"), "dinner": ("dinner", "dinner", "रात का खाना")}
WHO_YOU = {"en": "you", "hinglish": "aap", "hi": "आप"}


def lang_of(text):
    """The language of a sentence: "hi" for Devanagari, "hinglish" for Hindi words in Latin script, else "en"."""
    raw = text or ""
    if DEVANAGARI.search(raw):
        return "hi"
    if HINGLISH_STRONG.search(raw) or len(HINGLISH_WORDS.findall(raw)) >= 2:
        return "hinglish"                             # "BP ki goli" alone is an English sentence with a Hindi name
    return "en"


def tx(key, lang="en", **parts):
    """The reply text for a key in a language (English when the language is unknown)."""
    return T[key][LANG_INDEX.get(lang, 0)].format(**parts)


def who_piece(lang, person):
    """"for you" / "for Papa", in the language; the owner is "you" ("aapke liye")."""
    if person == OWNER:
        return tx("who_you", lang)
    return tx("who_for", lang, name=person)


def follow_text(follow, lang="en"):
    return tx("follow_missed" if follow == "missed" else "follow_each", lang)


TIME_OF_DAY = {"subah": ("subah", "subah", "सुबह"), "dopahar": ("dopahar", "dopahar", "दोपहर"),
               "shaam": ("shaam", "shaam", "शाम"), "raat": ("raat", "raat", "रात")}
NAME_WORDS = {"name", "naam", "नाम"}
REASON_WORDS = {"reason", "wajah", "वजह", "karan", "कारण"}
TIME_WORDS = {"skip", "time", "samay", "समय"}


def part_of_day(due):
    """The part of the day a dose is due in: subah 04:00 to 11:59, dopahar 12:00 to 15:59, shaam 16:00 to 19:59, raat."""
    hour = time.localtime(due).tm_hour
    if 4 <= hour < 12:
        return "subah"
    if 12 <= hour < 16:
        return "dopahar"
    if 16 <= hour < 20:
        return "shaam"
    return "raat"


def spoken(med, due, lang="en"):
    """The label Friday says for a dose: the chosen name, the chosen reason (the time of day when there is none), the
    owner's own words; the time of day when nothing was chosen."""
    say = med.get("say") or ""
    if say == "name":
        return med["name"]
    if say == "reason" and med.get("reason"):
        return tx("reason_item", lang, r=med["reason"])
    if say in ("", "none", "reason"):
        return tx("time_of_day", lang, part=TIME_OF_DAY[part_of_day(due)][LANG_INDEX.get(lang, 0)])
    return say


def _label(data, doses, lang):
    """The one label for doses asked together: each label once, joined with " aur "; a time-of-day label covers all."""
    meds = {med["id"]: med for med in data["medicines"]}
    time_of_day = spoken({}, doses[0]["due"], lang)
    labels = []
    for dose in doses:
        label = spoken(meds.get(dose["medicine"], {}), dose["due"], lang)
        if label == time_of_day:
            return time_of_day
        if label not in labels:
            labels.append(label)
    return tx("and", lang).join(labels)


def _says(say, name, reason, lang):
    """What the read-back and the list say Friday will say: the name, the reason, the time of day, or the owner's words."""
    if say == "name":
        return name
    if say == "reason" and reason:
        return tx("reason_item", lang, r=reason)
    if say in ("", "none", "reason", None):
        return tx("time_says", lang)
    return say


def say_part(say, name, reason, lang="en"):
    return tx("say_and", lang, says=_says(say or "", name, reason, lang))


def unreadable(lang="en"):
    return tx("unreadable", lang)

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
    lang: str = "en"                 # the language of the sentence that asked for it: "en", "hinglish" or "hi"
    say: str = ""                    # what Friday says aloud: "" (the time of day), "name", "reason", or the owner's own words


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
    lang: str = "en"
    say: str | None = None

    @property
    def times(self):
        return tuple(time for time, _label, _approx in self.slots)


@dataclass(frozen=True)
class Reply:
    text: str
    confirm: Change | None = None
    needs_unlock: bool = False
    wait: Intake | None = None      # the question asked: the next sentence (within 60 s) answers it
    scope: str | None = None        # records after Windows Hello: None for everyone, else that person ("" is the owner)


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
    if len(words) >= 3 and words[-2:] in (["le", "li"], ["le", "liya"]):
        return words[0], "taken", False                 # "Papa, Telma le li": the medicine's name is not needed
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
    """The stored medicine names and the owner's own spoken labels, or none when the file cannot be read
    (is_request never raises)."""
    try:
        meds = load()["medicines"]
    except Exception:
        return []
    names = [med["name"] for med in meds if med["name"]]
    return names + [med["say"] for med in meds if med.get("say") not in (None, "", "none", "name", "reason")]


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
                                      "when_asked": False, "lang": med.get("lang", "en"),
                                      "say": med.get("say", ""), "reason": med.get("reason", "")})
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
def _apply_answer(data, now, name, kind, bare, lang="en"):
    """(Reply or None, changed) for an answer. A bare yes or no needs the last question to be within the window."""
    last = data["last_ask"]
    if bare and kind in ("yes", "no"):
        if not last or not 0 <= now - last["at"] <= ASK_WINDOW:
            return None, False
        targets = [last["person"]]
    elif name and _key(name) in _people(data):
        targets = [_key(name)]
    else:
        targets = ([last["person"]] if last else []) + [OWNER]
    for target in targets:
        due = [dose for dose in data["doses"]
               if dose["person"] == target and dose["state"] == "open" and dose["due"] <= now]
        if due:
            break
    else:
        return None, False
    if bare:
        lang = due[0].get("lang", lang)               # a bare "haan" is answered in the question's language
    if kind in ("taken", "yes"):
        for dose in due:
            dose["state"] = "taken"
            dose["taken_at"] = now
        return Reply(_noted(data, target, now, lang)), True
    if kind == "skip":
        for dose in due:
            dose["state"] = "skipped"
        return Reply(tx("skipped", lang)), True
    return Reply(tx("later", lang)), False


def _noted(data, person, when, lang):
    """"Noted. You took the medicine at 9 am." (or with the person's name), in the language."""
    if person == OWNER:
        return tx("noted_you", lang, t=_clock(when))
    return tx("noted_other", lang, name=_display(data, person), t=_clock(when))
def _follow_of(data, dose):
    med = next((item for item in data["medicines"] if item["id"] == dose["medicine"]), None)
    return (med or {}).get("follow", "each")


def _group_ids(data, dose, states):
    return tuple(other["id"] for other in data["doses"]
                 if other["person"] == dose["person"] and other["state"] in states and other["due"] == dose["due"])


def _ask_for(data, dose, kind, ids):
    """The question or line for a dose, in the language its medicine was added in (a Devanagari add gets Devanagari),
    naming the label the owner chose for it (see spoken)."""
    lang = dose.get("lang", "en")
    group = [item for item in data["doses"] if item["id"] in ids]
    label = _label(data, group, lang)
    if dose["person"] == OWNER:
        return Ask("", tx(f"{kind}_owner", lang, m=label[:1].upper() + label[1:]), ids, kind)
    name = _display(data, dose["person"])
    return Ask(name, tx(kind, lang, name=name, m=label), ids, kind)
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
    person at one time are one message, in the language the medicine was added in. Call news_told(dose_ids) once said."""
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
            lang = doses[0].get("lang", "en")
            label = _label(data, doses, lang)
            if person == OWNER:
                message = tx("missed_you", lang, t=_clock_full(due), m=label)
            else:
                message = tx("missed_other", lang, name=_display(data, person), t=_clock_full(due), m=label)
            if all(dose["asks"] == 0 and dose.get("when", "none") == "none" for dose in doses):
                message += tx("couldnt_ask", lang)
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
    lang = lang_of(raw)
    try:
        with _lock:
            data = load()
            last = data.get("last_when")
            if not last or not 0 <= now - last["at"] <= WHEN_WINDOW:
                return None
            doses = [dose for dose in data["doses"] if dose["id"] in last["ids"] and dose.get("when") == "asked"]
            if not doses:
                return None
            if clean in ("abhi li", "abhi", "now", "abhi liya"):
                for dose in doses:
                    dose.update(state="taken", taken_at=now, when="now")
                reply = Reply(_noted(data, doses[0]["person"], now, lang))
            elif clean in ("nahi li", "not taken", "nahi", "nahi liya"):
                for dose in doses:
                    dose["when"] = "not_taken"
                reply = Reply(tx("stays_missed", lang))
            elif clean == "skip":
                for dose in doses:
                    dose.update(state="skipped", when="skip")
                reply = Reply(tx("skipped", lang))
            else:
                taken = _when_time(clean, doses[0]["due"], now)
                if taken is None:
                    return None                           # not an answer: the question stays open
                if taken == "future":
                    last["tries"] = last.get("tries", 0) + 1
                    if last["tries"] < 2:
                        save(data, now)
                        return Reply(_ask_for(data, doses[0], "when", ()).text)
                    for dose in doses:
                        dose["when"] = "unanswered"
                    reply = Reply(tx("stays_missed", lang))
                else:
                    for dose in doses:
                        dose.update(state="taken", taken_at=taken, when="time")
                    reply = Reply(_noted(data, doses[0]["person"], taken, lang))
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
def _med_text(med, lang="en"):
    labels = med.get("labels") or [_hm(*map(int, text.split(":"))) for text in med["times"]]
    rp = tx("rp", lang, r=med["reason"]) if med.get("reason") else ""
    return tx("med_item", lang, name=med["name"], labels=_join(labels), rp=rp,
              follow=follow_text(med.get("follow", "each"), lang)
              + say_part(med.get("say", ""), med["name"], med.get("reason", ""), lang))
def _person_text(data, key, now, lang="en"):
    name = _display(data, key)
    lines = []
    meds = [med for med in data["medicines"] if med["person"] == key and med["active"]]
    if meds:
        items = "; ".join(_med_text(med, lang) for med in meds)
        lines.append(tx("meds_you", lang, items=items) if key == OWNER else tx("meds_other", lang, name=name, items=items))
    recent = sorted((dose for dose in data["doses"] if dose["person"] == key and dose["due"] >= now - 7 * 86400),
                    key=lambda dose: dose["due"])
    for dose in recent:
        if dose["state"] == "taken":
            state = tx("st_taken", lang, t=_clock(dose["taken_at"]))
        elif dose["state"] == "skipped":
            state = tx("st_skipped", lang)
        elif dose["state"] == "missed":
            state = tx("st_missed", lang)
        else:
            state = tx("st_notyet", lang) if dose["due"] <= now else tx("st_later", lang)
        lines.append(tx("dose_line", lang, clock=_clock(dose["due"]), name=dose["name"], state=state))
    if not lines:
        return tx("nothing_for", lang, who=WHO_YOU[lang] if key == OWNER else name)
    return " ".join(lines)
def records(person, now=None, lang="en"):
    """The records for one person ('' is the owner) or, with person None, for everyone. Shows names and times only."""
    now = time.time() if now is None else now
    with _lock:
        data = load()
        if person is None:
            return " ".join(_person_text(data, key, now, lang) for key in _people(data)) or tx("none_set", lang)
        return _person_text(data, _key(person), now, lang)
# ---------------------------------------------------------------------------
# Replies and confirmation
# ---------------------------------------------------------------------------
def _reply_for(data, request, now, lang="en"):
    kind, payload = request
    if kind == "add_bad":
        return Reply(tx("refused", lang))
    if kind == "add":
        return _advance(intake_from_change(payload, lang))
    if kind == "stop":
        change = replace(payload, lang=lang)
        key = _key(change.person)
        found = [med for med in data["medicines"] if med["person"] == key and med["active"]
                 and med["name"].casefold() == change.medicine.casefold()]
        who = who_piece(lang, change.person)
        if not found:
            return Reply(tx("dont_have", lang, m=change.medicine, who=who))
        return Reply(tx("stop_q", lang, m=change.medicine, who=who), confirm=change)
    if payload is not None:
        key = _key(payload)
        if key != OWNER and key not in FAMILY_KEYS and key not in _people(data):
            return Reply(f"{tx('advice', lang)} {tx('forms', lang)}")     # a name nobody has medicines for: not ours to record
    # every records request needs Windows Hello: the owner's records; an elder's only through the owner
    return Reply("", needs_unlock=True, scope=None if payload is None else _key(payload))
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
WHEN_TOKEN = r"before|after|pehle|baad|पहले|बाद"
MEAL_TOKEN = r"evening tea|breakfast|nashta|nashte|नाश्ते|नाश्ता|lunch|लंच|dinner|डिनर|chai|चाय|khane|khana|खाने|खाना"
MEAL_FIRST = re.compile(rf"(?<!\w)(?P<when>{WHEN_TOKEN})(?!\w)\s+(?:(?:ke|se|के|से)\s+)?(?P<meal>{MEAL_TOKEN})(?!\w)", re.I)
MEAL_LAST = re.compile(rf"(?<!\w)(?P<meal>{MEAL_TOKEN})(?!\w)(?:\s+(?:ke|k|ka|के|का|की))?\s*(?:se\s+|से\s+)?"
                       rf"(?P<when>{WHEN_TOKEN})(?!\w)", re.I)
# a meal word's part of the day; None for the generic "khana", which takes the part said with it
MEAL_KEY = {"breakfast": "breakfast", "nashta": "breakfast", "nashte": "breakfast", "नाश्ते": "breakfast",
            "नाश्ता": "breakfast", "lunch": "lunch", "लंच": "lunch", "dinner": "dinner", "डिनर": "dinner",
            "evening tea": "evening tea", "chai": "evening tea", "चाय": "evening tea",
            "khane": None, "khana": None, "खाने": None, "खाना": None}
WHEN_OF_WORD = {"before": "before", "pehle": "before", "पहले": "before", "after": "after", "baad": "after",
                "बाद": "after"}
PART_OF_MEAL = {"breakfast": "morning", "lunch": "afternoon", "evening tea": "evening", "dinner": "night"}
NAME_FOR = re.compile(r"(?P<name>.+?)\s*,?\s+for\s+(?P<reason>.+)", re.I)
NAME_KE = re.compile(r"(?P<name>.+?)\s*,?\s+(?P<reason>.+?)\s+(?:ke\s+liye|के\s+लिए)", re.I)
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


def _say_of(text):
    """The answer to the say question: the name, the reason, the time of day (skip, time), or the owner's own words."""
    word = _clean(text).casefold()
    if word in NAME_WORDS:
        return "name"
    if word in REASON_WORDS:
        return "reason"
    if word in TIME_WORDS:
        return ""
    return _clean(text)


def _readback(change):
    lang = change.lang
    labels = change.labels or tuple(_hm(*map(int, t.split(":"))) for t in change.times)
    return tx("readback", lang, m=change.medicine, who=who_piece(lang, change.person), at=_join(labels),
              reason=tx("reason_for", lang, r=change.reason) if change.reason else "",
              follow=follow_text(change.follow, lang), say=say_part(change.say, change.medicine, change.reason, lang),
              alarm=tx("alarm", lang))
def _meal_slot(part, count, when, meal):
    clock = SCHEDULE[(when, meal)]
    said = (f"{part} {count}, " if count else "") + f"{when} {meal}"
    return (clock, f"{said}, {_hm(*map(int, clock.split(':')))}", True)


def _meal_matches(clean):
    """(position, when, meal) for each meal said with its before or after word, in either order ("after breakfast",
    "nashte ke baad", "रात के खाने से पहले"); meal is None for the generic "khana"."""
    found = {}
    for pattern in (MEAL_FIRST, MEAL_LAST):
        for match in pattern.finditer(clean):
            found.setdefault(match.start("meal"), (WHEN_OF_WORD[match.group("when").casefold()],
                                                   MEAL_KEY[match.group("meal").casefold()]))
    return [(position, when, meal) for position, (when, meal) in sorted(found.items())]


def _pair(parts, meals):
    """(pairs, pending): a meal takes the nearest part of its own part of the day; a meal with no part is a part of its
    own ("after breakfast" is morning); a part with no meal stays pending, to be asked. Parts are (position, part, count)."""
    free = list(parts)
    pairs = []
    for position, when, meal in meals:
        options = [item for item in free if meal is None or MEAL_OF_PART[item[1]] == meal]
        if options:
            item = min(options, key=lambda option: abs(option[0] - position))
            free.remove(item)
            pairs.append((item[0], item[1], item[2], when, meal or MEAL_OF_PART[item[1]]))
        elif meal is not None:
            pairs.append((position, PART_OF_MEAL[meal], None, when, meal))
    return sorted(pairs), [(part, count) for _position, part, count in sorted(free)]


def _slots_from(text):
    """(slots, pending, bad) for the words of a time answer: exact clock times, approximate parts (morning, night,
    ...) with a meal ("after breakfast", or the meal alone), waiting for a meal when none is said, and counts ("morning
    1", "1-0-1")."""
    clean = _clean(text).casefold()
    found = _split(clean)
    if found[2]:
        return [(t, _hm(*map(int, t.split(":"))), False) for t in found[2]], [], found[3]
    triple = re.fullmatch(r"(\d)\s*-\s*(\d)\s*-\s*(\d)", clean)
    if triple:
        parts = [(0, "morning", triple.group(1)), (1, "afternoon", triple.group(2)), (2, "night", triple.group(3))]
    else:
        parts = [(match.start(), PART_OF_WORD[(match.group(1) or match.group(3) or "").casefold()],
                  match.group(2) or match.group(4)) for match in PART_WORD.finditer(clean)]
    parts = [item for item in parts if item[2] != "0"]      # "1-0-1": no afternoon dose
    pairs, pending = _pair(parts, _meal_matches(clean))
    slots = [_meal_slot(part, count, when, meal) for _position, part, count, when, meal in pairs]
    return slots, pending, False


def _advance(intake):
    """The next question of a registration, or the read-back (Yes or No) when every part is known."""
    lang = intake.lang
    if intake.name is None:
        return Reply(tx("name_q", lang), wait=replace(intake, step="name"))
    if intake.reason is None:
        return Reply(tx("reason_q", lang), wait=replace(intake, step="reason"))
    if intake.pending:
        part, _count = intake.pending[0]
        return Reply(tx("meal_q", lang, meal=MEALS[MEAL_OF_PART[part]][LANG_INDEX[lang]]),
                     wait=replace(intake, step="meal"))
    if not intake.slots:
        return Reply(tx("time_q", lang), wait=replace(intake, step="time"))
    if any(approx for _t, _l, approx in intake.slots) and not intake.confirmed:
        return Reply(confirm_text(intake), wait=replace(intake, step="confirm"))
    if intake.follow is None:
        return Reply(tx("follow_q", lang), wait=replace(intake, step="follow"))
    if intake.say is None:
        return Reply(tx("say_q", lang), wait=replace(intake, step="say"))
    change = Change(intake.kind, intake.person, intake.name, intake.times, intake.reason, intake.follow,
                    tuple(label for _t, label, _approx in intake.slots), lang, intake.say)
    return Reply(_readback(change), confirm=change)
def confirm_text(intake):
    clocks = _join(_hm(*map(int, t.split(":"))) for t in intake.times)
    return tx("confirm_time", intake.lang, clocks=clocks)
def _name_and_reason(text):
    """(name, reason): "Testol for sugar", "Testol, sugar ke liye" and "Testol sugar के लिए" give the reason; (name, None)
    when no reason is said."""
    clean = _clean(text)
    named = NAME_FOR.fullmatch(clean) or NAME_KE.fullmatch(clean)
    if named:
        return named.group("name").strip(), named.group("reason").strip()
    return clean, None


def answer(intake, text, now=None):
    """The answer to a registration question: "cancel" or "no" drops it; anything else answers the question asked. The
    replies are in the language the registration started in."""
    lang = intake.lang
    word = _clean(text).casefold()
    if word in ("cancel", "no"):
        return Reply(tx("not_added", lang))
    if intake.step == "name":
        name, reason = _name_and_reason(text)
        if not name:
            return Reply(tx("name_q", lang), wait=intake)
        return _advance(replace(intake, name=name, reason=intake.reason if reason is None else reason))
    if intake.step == "reason":
        return _advance(replace(intake, reason="" if word == "skip" else _clean(text)))
    if intake.step == "meal":
        when = re.search(rf"(?<!\w)({WHEN_TOKEN})(?!\w)", word)
        if when is None:
            meal = MEALS[MEAL_OF_PART[intake.pending[0][0]]][LANG_INDEX[lang]]
            return Reply(tx("meal_q", lang, meal=meal), wait=intake)
        part, count = intake.pending[0]
        slot = _meal_slot(part, count, WHEN_OF_WORD[when.group(1).casefold()], MEAL_OF_PART[part])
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
    if intake.step == "say":
        return _advance(replace(intake, say=_say_of(text)))
    slots, pending, _bad = _slots_from(text)                # the time step
    if slots or pending:
        return _advance(replace(intake, slots=tuple(slots), pending=tuple(pending), confirmed=False))
    return Reply(tx("time_q", lang), wait=replace(intake, step="time"))
def trigger_intake(rest, who=None, lang="en"):
    """The registration a trigger sentence starts: the name (medicine words removed), the reason, the exact times."""
    name, for_who, times, bad, reason = _split(rest or "")
    name = " ".join(MED_NAME_WORDS.sub(" ", name).split())
    slots = () if bad else tuple((t, _hm(*map(int, t.split(":"))), False) for t in times)
    person = _name(for_who) if for_who else (who if who is not None else OWNER)
    return Intake("add", person, name or None, reason or None, "", slots, lang=lang)
def intake_from_change(change, lang="en"):
    slots = tuple((t, _hm(*map(int, t.split(":"))), False) for t in change.times)
    return Intake("add", change.person, change.medicine or None, change.reason or None, "", slots, lang=lang)
def start(raw):
    """The Reply that starts a registration (an add form, or a trigger sentence), or None. Reads no file."""
    if ONE_OFF.search(raw):
        return None                                   # "in 20 minutes", "tomorrow": an ordinary reminder
    lang = lang_of(raw)
    clean = _clean(raw)
    match = YAAD_START.fullmatch(clean)                # before the add forms: "meri dawai" + "yaad rakho" is no name
    if match:
        who = _name(match.group("who")) if match.group("who") else None
        return _advance(trigger_intake(match.group("rest"), who, lang))
    request = _parse_request(raw)
    if request is not None and request[0] == "add":
        return _advance(intake_from_change(request[1], lang))
    if request is not None and request[0] == "add_bad":
        return Reply(tx("refused", lang))
    match = ADD_START.fullmatch(clean)
    if match:
        return _advance(trigger_intake(match.group("rest"), None, lang))
    match = TAKE_START.fullmatch(clean)
    if match and (MED_WORD.search(match.group("rest")) or TABLET.search(match.group("rest"))):
        return _advance(trigger_intake(match.group("rest"), None, lang))
    return None
def is_echo(text, spoken):
    """True when a talk-over is made of the words of the question Friday said (her own voice heard back)."""
    heard = _clean(text).casefold().split()
    said = set(_clean(spoken).casefold().split())
    return len(heard) >= 2 and bool(said) and set(heard) <= said


def ends_wait(text, step=""):
    """True when a sentence after a registration question is not the answer: a command, a reminder, a question, or more
    than eight words. "skip", "cancel" and "no" are always answers to it. At the say question a medicine word alone is
    the label the owner said, so only a command, a reminder, a question or a long sentence ends the wait there."""
    raw = text or ""
    word = _clean(raw).casefold()
    if word in ("skip", "cancel", "no"):
        return False
    if step == "say":
        return bool(start(raw) is not None or _parse_request(raw) is not None or REMIND.search(raw)
                    or raw.strip().endswith("?") or len(word.split()) > 8)
    return bool(is_request(raw) or REMIND.search(raw) or raw.strip().endswith("?") or len(word.split()) > 8)


def confirm(change, now=None):
    """Stores a change the user said yes to, and returns the reply in the change's language."""
    now = time.time() if now is None else now
    lang = change.lang
    with _lock:
        data = load()
        key = _key(change.person)
        who = who_piece(lang, change.person)
        if change.kind == "stop":
            found = [med for med in data["medicines"] if med["person"] == key and med["active"]
                     and med["name"].casefold() == change.medicine.casefold()]
            if not found:
                return tx("dont_have", lang, m=change.medicine, who=who)
            for med in found:
                med["active"] = False
                data["doses"] = [dose for dose in data["doses"]
                                 if not (dose["medicine"] == med["id"] and dose["state"] == "open"
                                         and dose["due"] > now)]
            save(data, now)
            return tx("stopped", lang, m=change.medicine, who=who)
        same = [med for med in data["medicines"] if med["person"] == key and med["active"]
                and med["name"].casefold() == change.medicine.casefold()]
        if same:
            same[0]["times"] = list(change.times)
            same[0]["added"] = now
            same[0]["reason"] = change.reason
            same[0]["follow"] = change.follow
            same[0]["labels"] = list(change.labels)
            same[0]["lang"] = lang
            same[0]["say"] = change.say
        else:
            data["medicines"].append({"id": uuid.uuid4().hex, "person": key, "who": change.person,
                                      "name": change.medicine, "times": list(change.times), "added": now,
                                      "active": True, "reason": change.reason, "follow": change.follow,
                                      "labels": list(change.labels), "lang": lang,
                                      "say": change.say})
        at = _join(change.labels) if change.labels else _times_text(change.times)
        text = tx("added", lang, m=change.medicine, who=who, at=at)
        if key != OWNER and key not in data["noted"]:
            data["noted"].append(key)
            text += " " + tx("elder", lang, name=change.person)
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
    names = {name.casefold() for name in _stored_names()}
    low = _clean(raw).casefold()
    return any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", low) for name in names)


def handle(text, now, spoken_over=False):
    """The Reply for a medicine sentence, or None when the text is not one. spoken_over: the turn arrived while Friday
    was speaking, so an answer records nothing and returns None."""
    raw = text or ""
    lang = lang_of(raw)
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
            reply, applied = _apply_answer(data, now, name, kind, bare, lang)
            if changed or applied:
                save(data, now)
        return reply
    request = _parse_request(raw)
    if request is None:
        return Reply(f"{tx('advice', lang)} {tx('forms', lang)}") if _is_medicine_talk(raw) else None
    with _lock:
        data = load()
        changed = _sync(data, now)
        reply = _reply_for(data, request, now, lang)
        if changed:
            save(data, now)
    return reply
