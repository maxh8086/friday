"""
Today's calendar from Google (calendar_read.py): recognises a calendar request, reads today's events and says the
counts and times aloud. Titles and places go to the HUD only, never to a model, the request log or the store.
"""

import re
from datetime import datetime, timedelta

import google_auth
import hindi_replies

CALENDAR_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
MAX_EVENTS = 50
OTHER_DAYS = ("tomorrow", "yesterday", "this week", "next week")

_DAY = r"(?: (?:for )?(?P<day>today|tomorrow|yesterday|this week|next week))?"
_PATTERNS = [re.compile(base + _DAY) for base in (
    r"what'?s on my (?:calendar|schedule)",
    r"what is on my (?:calendar|schedule)",
    r"(?:show|check|read|tell me|display) (?:me )?my (?:calendar|schedule)",
    r"what'?s my (?:schedule|calendar|meetings|events|appointments)",
    r"what (?:meetings|events|appointments) do i have",
    r"what do i have on my (?:calendar|schedule)",
    r"what (?:are|is) my (?:meetings|events|appointments)",
    r"do i have any (?:meetings|events|appointments)",
    r"any (?:meetings|events|appointments)",
    r"today'?s (?:meetings|events|schedule|calendar)",
    r"aaj (?:ki|ke) (?:meetings?|events?|schedule|calendar)(?: batao| dikhao)?",
    r"aaj koi (?:meeting|event)(?: hai)?(?: kya)?",
    r"mera (?:calendar|schedule)(?: dikhao| batao)?",
    r"आज की (?:मीटिंग|मीटिंग्स|इवेंट)(?: बताओ| दिखाओ)?",
    r"आज कोई (?:मीटिंग|इवेंट)(?: है)?(?: क्या)?",
    r"मेरा (?:कैलेंडर|शेड्यूल)(?: दिखाओ| बताओ)?",
)]
# "am i free" needs its day: a bare "am i free" or "am i free to talk about python" is not a calendar request.
_PATTERNS.append(re.compile(r"am i free (?:for )?(?P<day>today|tomorrow|yesterday|this week|next week)"))


def request_kind(text):
    """"today" for a request for today's calendar, "other_day" for another day, else None."""
    t = google_auth.tidy_request(text)
    for pattern in _PATTERNS:
        match = pattern.fullmatch(t)
        if match:
            return "other_day" if match.group("day") in OTHER_DAYS else "today"
    return None


def _text(value, limit):
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", value)).strip()[:limit]


def _local(value):
    if not isinstance(value, str):
        return None
    try:
        return google_auth.naive_local(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        return None


def _clock(moment):
    return moment.strftime("%I:%M %p").lstrip("0").lower()


def _declined(item):
    for guest in item.get("attendees") or []:
        if isinstance(guest, dict) and guest.get("self") and guest.get("responseStatus") == "declined":
            return True
    return False


def _event(item, midnight):
    if not isinstance(item, dict) or item.get("status") == "cancelled" or _declined(item):
        return None
    title = _text(item.get("summary"), 200) or "(no title)"
    location = _text(item.get("location"), 200)
    start_part = item.get("start") if isinstance(item.get("start"), dict) else {}
    end_part = item.get("end") if isinstance(item.get("end"), dict) else {}
    if "dateTime" in start_part:
        start = _local(start_part["dateTime"])
        if start is None:
            return None
        end = _local(end_part.get("dateTime"))
        if start < midnight:   # began before today and is still on
            when = f"Until {_clock(end)}" if end else "Started before today"
            return {"when": when, "start": "", "title": title, "location": location}
        when = f"{_clock(start)} to {_clock(end)}" if end and end > start else _clock(start)
        return {"when": when, "start": _clock(start), "title": title, "location": location}
    if "date" in start_part:
        return {"when": "All day", "start": "", "title": title, "location": location}
    return None


def today(now=None):
    """Today's events (local time) as {"events": [...], "more": bool}. One GET to the primary calendar."""
    now = google_auth.naive_local(now) if now is not None else datetime.now()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    params = [("timeMin", midnight.astimezone().isoformat()),
              ("timeMax", (midnight + timedelta(days=1)).astimezone().isoformat()),
              ("singleEvents", "true"), ("orderBy", "startTime"), ("maxResults", str(MAX_EVENTS))]
    data = google_auth.api(CALENDAR_URL, params)
    events = []
    for item in data.get("items") or []:
        event = _event(item, midnight)
        if event is not None:
            events.append(event)
    return {"events": events, "more": bool(data.get("nextPageToken"))}


def _join(items):
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def spoken(result, hindi=False):
    """Counts and times only: never a title or a place. hindi=True gives the Hindi sentence."""
    if hindi:
        return hindi_replies.calendar_spoken(result)
    events = result.get("events") or []
    more = bool(result.get("more"))
    if not events and not more:
        return "There is nothing on your calendar today."
    if more:
        count = "more than 50 events"
    else:
        count = f"{len(events)} event" + ("" if len(events) == 1 else "s")
    starts = [e["start"] for e in events if e.get("start")]
    others = [e for e in events if not e.get("start")]
    all_day = sum(1 for e in others if e.get("when") == "All day")
    running = len(others) - all_day
    if more:
        detail = ""
    elif not starts and not running:
        detail = ", all day"
    else:
        parts = []
        if starts:
            parts.append("at " + _join(starts))
        if all_day:
            parts.append(f"{all_day} all day")
        if running:
            parts.append(f"{running} already running")
        detail = ", " + parts[0] + "".join(f", and {part}" for part in parts[1:])
    names = "Its name is on the screen." if len(events) == 1 and not more else "Their names are on the screen."
    return f"You have {count} today{detail}. {names}"
