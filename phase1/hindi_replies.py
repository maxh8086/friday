"""
Hindi replies for the fixed mail, LinkedIn mail, calendar, daily summary and reminder-list answers (v0.2.52).
Pure functions, no I/O: the callers pass in counts and times and get the spoken sentence. Senders, subjects and
titles never appear in these sentences. Error sentences and every English sentence stay in their own modules.
"""

import re

import hindi

ROMAN_HINDI_WORDS = frozenset({
    "hai", "hain", "kya", "koi", "aaj", "aaya", "aayi", "mera", "meri", "mere", "batao", "dikhao", "karo", "nahi",
    "naya", "nayi", "hua",
})
MORE = "50 से ज़्यादा"


def wants(text):
    """True when the request is Hindi: Devanagari, a Hindi name, or two or more romanised Hindi words.
    False for 'in english' (the request asks for English)."""
    text = text or ""
    if hindi.ENGLISH_REQUEST.search(text):
        return False
    if hindi.looks_hindi(text):
        return True
    words = set(re.findall(r"[a-z]+", text.lower()))
    return len(words & ROMAN_HINDI_WORDS) >= 2


def _is(n):
    return "है" if n == 1 else "हैं"


def _join_and(items, separator=" और "):
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + separator + items[-1]


# ---------------------------------------------------------------------------
# Mail
# ---------------------------------------------------------------------------
def mail_spoken(result):
    mails = result.get("mails") or []
    more = bool(result.get("more"))
    if not mails and not more:
        return "आज आपके इनबॉक्स में कोई मेल नहीं है।"
    n = len(mails)
    count = MORE if more else str(n)
    verb = "हैं" if more else _is(n)
    unread = sum(1 for m in mails if m["unread"])
    unread_part = f"{unread} बिना पढ़े" if unread else "कोई भी बिना पढ़ा नहीं"
    sentences = [f"आज आपके इनबॉक्स में {count} मेल {verb}, {unread_part}।"]
    social = sum(1 for m in mails if m["category"] in ("promotions", "social"))
    if social:
        sentences.append(f"इनमें से {social} प्रमोशन या सोशल {_is(social)}।")
    sentences.append("भेजने वाला और विषय स्क्रीन पर हैं।" if n == 1 else "भेजने वाले और विषय स्क्रीन पर हैं।")
    linkedin = sum(1 for m in mails if m["linkedin"])
    if linkedin:
        sentences.append(f"{linkedin} LinkedIn से {_is(linkedin)}। देखने के लिए कहिए: show my LinkedIn mail.")
    return " ".join(sentences)


def linkedin_spoken(result):
    mails = result.get("mails") or []
    tail = " मैंने सिर्फ़ सबसे नए 50 मेल देखे हैं।" if result.get("more") else ""
    if not mails:
        return "आपके इनबॉक्स में कोई LinkedIn मेल नहीं है।" + tail
    if len(mails) == 1:
        return "आपके इनबॉक्स में 1 LinkedIn मेल है। वह स्क्रीन पर है।" + tail
    return f"आपके इनबॉक्स में {len(mails)} LinkedIn मेल हैं। वे स्क्रीन पर हैं।" + tail


# ---------------------------------------------------------------------------
# Calendar
# ---------------------------------------------------------------------------
def calendar_spoken(result):
    events = result.get("events") or []
    more = bool(result.get("more"))
    if not events and not more:
        return "आज आपके कैलेंडर में कुछ नहीं है।"
    count = MORE if more else str(len(events))
    verb = "हैं" if more else _is(len(events))
    starts = [e["start"] for e in events if e.get("start")]
    others = [e for e in events if not e.get("start")]
    all_day = sum(1 for e in others if e.get("when") == "All day")
    running = len(others) - all_day
    if more:
        detail = ""
    elif not starts and not running:
        detail = ", पूरे दिन का"
    else:
        parts = []
        if starts:
            parts.append(f"{_join_and(starts)} बजे")
        if all_day:
            parts.append(f"{all_day} पूरे दिन के")
        if running:
            parts.append(f"{running} अभी चल रहे")
        detail = ", " + ", और ".join(parts)
    names = "उसका नाम स्क्रीन पर है।" if len(events) == 1 and not more else "उनके नाम स्क्रीन पर हैं।"
    return f"आज आपके {count} इवेंट {verb}{detail}। {names}"


# ---------------------------------------------------------------------------
# Daily summary (the spoken line)
# ---------------------------------------------------------------------------
def daily_spoken(event_count, events_more, mail_count, mails_more, unread, actions):
    """actions: a list of (action, count) with action in trash, archive, read, unread; only the ones that happened."""
    if events_more:
        event_part = "50 से ज़्यादा इवेंट हैं"
    elif not event_count:
        event_part = "कोई इवेंट नहीं है"
    else:
        event_part = f"{event_count} इवेंट {_is(event_count)}"
    if mails_more:
        mail_part = "इनबॉक्स में 50 से ज़्यादा मेल हैं"
    elif not mail_count:
        mail_part = "इनबॉक्स में कोई मेल नहीं है"
    else:
        unread_part = f"{unread} बिना पढ़े" if unread else "कोई भी बिना पढ़ा नहीं"
        mail_part = f"इनबॉक्स में {mail_count} मेल {_is(mail_count)}, {unread_part}"
    labels = {"trash": "Trash में डाले", "archive": "archive किए", "read": "पढ़े हुए किए", "unread": "बिना पढ़े किए"}
    parts = [f"{count} {labels[action]}" for action, count in actions if count]
    note = ("Friday से आपने " + _join_and(parts) + "। ") if parts else ""
    return f"आज आपके {event_part} और {mail_part}। {note}बाकी जानकारी स्क्रीन पर है।"


# ---------------------------------------------------------------------------
# Reminders list
# ---------------------------------------------------------------------------
def reminders_none():
    return "आपका कोई reminder या timer नहीं है।"


def reminders_list(count, parts):
    whose = "आपका" if count == 1 else "आपके"
    return f"{whose} {count} reminder या timer {_is(count)}: " + "; ".join(parts) + "।"


# ---------------------------------------------------------------------------
# A new reminder: the yes or no question, then the answer to it
# ---------------------------------------------------------------------------
def reminder_question(day, clock, text):
    """day is आज or कल; clock is 6:00 pm; text is "" when the request named no words."""
    tail = f": {text}" if text else ""
    return f"{day} {clock} पर reminder लगाऊँ{tail}. हाँ या नहीं?"


def reminder_set(day, clock, text):
    tail = f": {text}" if text else ""
    return f"{day} {clock} पर reminder लग गया{tail}।"


def reminder_not_set():
    return "ठीक है, reminder नहीं लगाया।"


def reminder_passed():
    return "वह समय निकल चुका है, इसलिए मैंने reminder नहीं लगाया।"
