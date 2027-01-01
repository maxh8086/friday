"""
How a broker answer is given (plan item P.6): full, short or silent. Silent: nothing is spoken, the answer is read in
the chat. The saved type, office hours and "others in the room" are settings; the two commands and the time another
voice was last heard live in Style, in memory.

Order, first that applies: muted; a word in the request; a spoken change made during office hours or while others are
heard; office hours or others heard (silent); the saved type.
"""

import re
from datetime import datetime, timedelta

import settings

OTHERS_SECONDS = 600
SILENT, SHORT, FULL = "silent", "short", "full"

_STYLE_WORDS = {
    SHORT: ("short", "chhote", "chote", "छोटे"),
    SILENT: ("silent", "chup", "चुप"),
    FULL: ("full", "poore", "pure", "पूरे"),
}
_STYLE_FORMS = ("broker replies {w}", "broker answers {w}", "broker ke jawab {w}", "ब्रोकर के जवाब {w}")
_COMMANDS = {
    ("office", True): ("silent in office hours", "be silent in office hours", "office hours silent",
                       "office hours mein chup raho", "office mein chup raho", "ऑफिस में चुप रहो",
                       "ऑफिस के समय चुप रहो"),
    ("office", False): ("don't be silent in office hours", "office hours silent off", "office hours silent band karo",
                        "ऑफिस में चुप मत रहो"),
    ("others", True): ("silent when others are here", "be silent when others are here", "log ho to chup raho",
                       "koi aur ho to chup raho", "कोई और हो तो चुप रहो"),
    ("others", False): ("don't be silent when others are here", "others silent off", "log ho to bhi bolo",
                        "कोई और हो तो भी बोलो"),
    ("triggers", True): ("tell me when triggers execute", "tell me when a trigger executes", "trigger news on",
                         "trigger ki khabar do", "ट्रिगर की खबर दो"),
    ("triggers", False): ("stop telling me about triggers", "trigger news off", "trigger ki khabar band karo",
                          "ट्रिगर की खबर बंद करो"),
}
_TIME = r"(\d{1,2})(?:[:.](\d\d))?(?: ?(am|pm))?"
_HOURS = re.compile(rf"(?:(?:set )?office hours(?: from)?|ऑफिस का समय) {_TIME} (?:to|se|से) {_TIME}(?: (?:tak|तक))?")
_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def _clock(hour, minute, half):
    hour, minute = int(hour), int(minute or 0)
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half == "pm" else 0)
    return f"{hour:02d}:{minute:02d}" if hour < 24 and minute < 60 else None


def _hours(sentence):
    """("HH:MM", "HH:MM") from "office hours 9 to 6", else None. An end with no am or pm at or before the start is read
    as the afternoon when that places it after the start."""
    found = _HOURS.fullmatch(sentence.translate(_DIGITS))
    if not found:
        return None
    start, end = _clock(*found.groups()[:3]), _clock(*found.groups()[3:])
    if start is None or end is None or (start == end and not found[3] and not found[6]):
        return None
    if end <= start and not found[6] and int(end[:2]) < 12:
        afternoon = f"{int(end[:2]) + 12:02d}{end[2:]}"
        if afternoon > start:
            end = afternoon
    return (start, end) if start != end else None


def _clean(text):
    return " ".join(str(text or "").strip().lower().replace("’", "'").rstrip(".!?।").split())


def command(text):
    """("style", type), ("office", on), ("hours", (start, end)), ("others", on) or ("triggers", on) when the whole
    sentence is one of these, else None."""
    sentence = _clean(text)
    for style, words in _STYLE_WORDS.items():
        if sentence in {form.format(w=word) for form in _STYLE_FORMS for word in words}:
            return ("style", style)
    for key, forms in _COMMANDS.items():
        if sentence in forms:
            return key
    times = _hours(sentence)
    return ("hours", times) if times else None


def strip_one_off(text):
    """(the text without a last word that names a type, that type or None). The word alone is left as it is."""
    words = str(text or "").split()
    if len(words) > 1:
        last = _clean(words[-1])
        for style, forms in _STYLE_WORDS.items():
            if last in forms:
                return " ".join(words[:-1]), style
    return str(text or ""), None


def _office_window(now):
    """The date the current office-hours window began, or None outside office hours (weekdays only)."""
    on, start, end = settings.office_hours()
    if not on or start == end:
        return None
    clock = now.strftime("%H:%M")
    if start < end:
        day = now.date() if start <= clock < end else None
    elif clock >= start:
        day = now.date()
    else:                                  # across midnight: the morning belongs to the day before
        day = now.date() - timedelta(days=1) if clock < end else None
    return day if day is not None and day.weekday() < 5 else None


class Style:
    def __init__(self):
        self._other_at = None          # monotonic time another voice was last heard
        self._chosen = None            # (type, office window it was made in or None, made while others were heard)

    def _others(self, mono):
        return (settings.silent_with_others() and self._other_at is not None
                and mono - self._other_at < OTHERS_SECONDS)

    def note_other_voice(self, mono):
        if self._chosen and self._chosen[2] and not self._others(mono):
            self._chosen = None        # the earlier visit ended: its change does not carry over
        self._other_at = mono

    def choose(self, style, now, mono):
        """A spoken change. It is also saved; made during office hours or with others heard, it overrides them until
        they end."""
        settings.save_broker_reply(style)
        window, others = _office_window(now), self._others(mono)
        self._chosen = (style, window, others) if window or others else None

    def current(self, now: datetime, mono: float, one_off=None, muted=False):
        if muted:
            return SILENT
        if one_off:
            return one_off
        window, others = _office_window(now), self._others(mono)
        if self._chosen:
            style, chosen_window, chosen_others = self._chosen
            held_office = window is not None and window == chosen_window
            held_others = others and chosen_others
            if held_office or held_others:
                if (window is None or held_office) and (not others or held_others):
                    return style
            else:
                self._chosen = None
        if window or others:
            return SILENT
        return settings.broker_reply()
