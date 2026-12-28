"""
Questions about earlier chat, for the Local engine. The saved turns (conversations.timed_turns) go into the system
prompt as a record with local times, filtered by the day and the hour the question names. Pure: standard library
only. The caller passes the turns and the time; nothing is read here.
"""

import re
from datetime import datetime, timedelta

LINE_CHARS = 160                                  # each text is cut to this many characters
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
HEADER = ("Saved chat record (local times; it is now {stamp}). Answer questions about earlier talk from this record "
          "only. If it is not here, say you have no record of it; do not guess.")
EMPTY = "The record is empty."
NO_MATCH = ("Nothing was saved for the time asked about. Say that first. The lines below are from other times; "
            "give the time of any you mention.")

# Words that ask about earlier talk (English, Hinglish, Hindi). Each is matched as a whole word.
RECALL_WORDS = re.compile(
    r"\b(?:talk(?:ed)?\s+about|talking\s+about|we\s+(?:talked|discussed|said)|i\s+(?:asked|said|told)|"
    r"you\s+(?:asked|said|told)|did\s+(?:i|we|you)\s+(?:ask|say|said|tell|talk|discuss)|"
    r"what\s+(?:did|have)\s+(?:i|we|you)|earlier|chat|transcript|conversation|pucha|poocha|"
    r"baat\s+(?:kar|ki|hui|hue))\b", re.IGNORECASE)
RECALL_HINDI = re.compile(r"बात|चैट|हिस्ट्री|पूछ")

# कल is matched as a whole word only: it is also inside आजकल and निकली
YESTERDAY = re.compile(r"\byesterday\b|\bkal\b|(?<![ऀ-ॿ])कल(?![ऀ-ॿ])", re.IGNORECASE)
TODAY = re.compile(r"\btoday\b|\baaj\b|(?<![ऀ-ॿ])आज(?![ऀ-ॿ])", re.IGNORECASE)
# "not yesterday", "कल नहीं": the day the speaker is ruling out
NOT_YESTERDAY = re.compile(r"\bnot\s+yesterday\b|\bkal\s+nah[iy]n?\b|(?<![ऀ-ॿ])कल\s+नहीं", re.IGNORECASE)
PARTS = (   # (first hour, hour after the last), with the words that name the part of the day
    ((5, 12), re.compile(r"\bmorning\b|\bsubah\b|सुबह", re.IGNORECASE)),
    ((12, 17), re.compile(r"\bafternoon\b|\bdopahar\b|दोपहर", re.IGNORECASE)),
    ((17, 21), re.compile(r"\bevening\b|\bshaam\b|शाम", re.IGNORECASE)),
    ((21, 24), re.compile(r"\bnight\b|\braat\b|रात", re.IGNORECASE)),
)
# "between 2 and 3", "2 to 3", "2 से 3", "2 se 3"; a range with no am or pm from 1 to 7 is in the afternoon
HOUR_RANGE = re.compile(r"(?<![\d:])(\d{1,2})\s*(am|pm)?\s*(?:and|to|से|se)\s*(\d{1,2})\s*(am|pm)?(?![\d:])",
                        re.IGNORECASE)


def wants(text):
    """True when the text asks about earlier talk (the saved chat). Other questions get no record."""
    text = text or ""
    return bool(RECALL_WORDS.search(text) or RECALL_HINDI.search(text))


# one time: "around 1 pm", "at 9 am", "3 बजे", "11 baje"
ONE_HOUR = re.compile(r"(?<![\d:])(\d{1,2})\s*(?::\d\d)?\s*(am\b|pm\b|बजे|baje\b)", re.IGNORECASE)


def names_time(text):
    """True when the question names a day or a time, so it is answered from the timed record alone."""
    return _day(text or "") is not None or _hours(text or "") is not None


def _part_of_day(text):
    for hours, pattern in PARTS:
        if pattern.search(text):
            return hours
    return None


def _hour(value, marker):
    hour = value
    if marker == "pm" and hour < 12:
        hour += 12
    elif marker == "am" and hour == 12:
        hour = 0
    elif not marker and 1 <= hour <= 7:
        hour += 12                                 # "2 to 3" means the afternoon
    return hour


def _hours(text):
    """(first hour, hour after the last) the question names, or None. An explicit range wins over a part of the day."""
    match = HOUR_RANGE.search(text)
    if match:
        marker = (match.group(2) or match.group(4) or "").lower()
        first = _hour(int(match.group(1)), marker)
        last = _hour(int(match.group(3)), marker)
        if 0 <= first <= 23 and 0 <= last <= 23:
            return first, last if last > first else first + 1
    match = ONE_HOUR.search(text)
    if match:
        marker = match.group(2).lower()
        hour = _hour(int(match.group(1)), marker if marker in ("am", "pm") else "")
        if 0 <= hour <= 23:
            return hour, hour + 1
    return _part_of_day(text)


def _day(text):
    """-1 for yesterday, 0 for today, None for every day. A part of the day with no day word means today, and so
    does ruling yesterday out."""
    if NOT_YESTERDAY.search(text):
        return 0
    if YESTERDAY.search(text):
        return -1
    if TODAY.search(text) or _part_of_day(text):
        return 0
    return None


def _stamp(moment):
    return f"{moment.day:02d} {MONTHS[moment.month - 1]} {moment.hour:02d}:{moment.minute:02d}"


def _line(item, now):
    moment = datetime.fromtimestamp(item["ts"])
    ago = (now.date() - moment.date()).days
    day = {0: "today", 1: "yesterday"}.get(ago, f"{moment.day:02d} {MONTHS[moment.month - 1]}")
    who = "You" if item.get("role") == "user" else "Friday"
    text = " ".join(str(item.get("text", "")).split())[:LINE_CHARS]
    return f"[{day} {moment.hour:02d}:{moment.minute:02d}] {who}: {text}"


def _on_day(turns, day, moment):
    wanted = (moment + timedelta(days=day)).date()
    return [item for item in turns if datetime.fromtimestamp(item["ts"]).date() == wanted]


def _matching(turns, day, hours, moment):
    chosen = turns if day is None else _on_day(turns, day, moment)
    if hours is not None:
        chosen = [item for item in chosen if hours[0] <= datetime.fromtimestamp(item["ts"]).hour < hours[1]]
    return chosen


def block(turns, text, now, budget=6000):
    """The saved record for the system prompt: a header, then one line per turn (local times), filtered by the
    day and hour the question names. Within budget characters: the oldest Friday lines go first, then the oldest
    You lines. The header always stays."""
    moment = datetime.fromtimestamp(now)
    header = HEADER.format(stamp=_stamp(moment))
    turns = sorted((item for item in turns or [] if item.get("engine") != "greeting"), key=lambda item: item["ts"])
    if not turns:
        return header + "\n" + EMPTY
    day, hours = _day(text or ""), _hours(text or "")
    chosen = _matching(turns, day, hours, moment)
    note = ""
    if not chosen:
        note = NO_MATCH
        chosen = _on_day(turns, 0 if day is None else day, moment) or turns
    entries = [(item.get("role"), _line(item, moment)) for item in chosen]

    def assemble():
        return "\n".join([header] + ([note] if note else []) + [line for _, line in entries])

    total = len(assemble())
    while total > budget and entries:
        index = next((i for i, (role, _) in enumerate(entries) if role != "user"), 0)   # oldest Friday line first
        total -= len(entries[index][1]) + 1
        del entries[index]
    return assemble()
