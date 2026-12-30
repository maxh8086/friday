"""
The daily summary (daily.py): today's events and mail, and what Friday did to the mail today, as counts. It is
built by code, with no model. The HUD gets the rows (events, then the main mail); the spoken line has counts only.
It is said once a day, at the first greeting, and on request ("daily summary").
"""

import json
import os
import re
from datetime import date, datetime
from pathlib import Path

import calendar_read
import mail
import mail_actions
import google_auth
import hindi_replies

HERE = Path(__file__).parent
STATE_FILE = HERE / "data" / "daily.json"   # module global: the tests point it elsewhere; only a date is kept
_REQUESTS = [re.compile(p) for p in (
    r"(?:give me )?(?:my )?daily summary",
    r"(?:summary|summarise|summarize) of (?:my|the) day",
    r"(?:summarise|summarize) my day",
    r"my day summary",
    r"today'?s summary",
    r"summary for today",
    r"aaj ka (?:summary|saar|saara)",
    r"आज का सार(?: बताओ| दिखाओ)?",
)]


def is_request(text):
    """True for "daily summary", "summary of my day", "aaj ka summary" and the like."""
    t = google_auth.tidy_request(text)
    return any(pattern.fullmatch(t) for pattern in _REQUESTS)


def _counts(items, unit):
    return f"{len(items)} {unit}" + ("" if len(items) == 1 else "s")


def build(now=None, hindi=False, shown=None):
    """(spoken, view) for today: counts only in the spoken line; the view has the events, then the main mail.
    hindi=True gives the Hindi spoken line; the view is the same. shown, a list, gets the mail items put in the rows,
    in row order (for "read the first one", v0.2.63)."""
    now = google_auth.naive_local(now) if now is not None else datetime.now()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    events = calendar_read.today(now)
    mails = mail.today(now)
    actions = mail_actions.ours(midnight.timestamp())

    event_list = events["events"]
    if events["more"]:
        event_part = "more than 50 events"
    elif not event_list:
        event_part = "no events"
    else:
        event_part = _counts(event_list, "event")
    mail_list = mails["mails"]
    if mails["more"]:
        mail_part = "more than 50 mails in your inbox"
    elif not mail_list:
        mail_part = "no mail in your inbox"
    else:
        unread = sum(1 for m in mail_list if m["unread"])
        mail_part = f"{_counts(mail_list, 'mail')} in your inbox, {unread or 'none'} unread"

    counts = {action: sum(1 for _, done, _ in actions if done == action)
              for action in ("trash", "archive", "read", "unread")}
    parts = []
    if counts["trash"]:
        parts.append(f"moved {counts['trash']} to Trash")
    if counts["archive"]:
        parts.append(f"archived {counts['archive']}")
    if counts["read"]:
        parts.append(f"marked {counts['read']} read")
    if counts["unread"]:
        parts.append(f"marked {counts['unread']} unread")
    joined = (", ".join(parts[:-1]) + " and " + parts[-1]) if len(parts) > 1 else (parts[0] if parts else "")
    note = ("With Friday you " + joined + ".") if parts else ""
    spoken = f"Today you have {event_part} and {mail_part}. " + (note + " " if note else "") + \
        "Details are on the screen."
    if hindi:
        unread_mails = sum(1 for m in mail_list if m["unread"])
        spoken = hindi_replies.daily_spoken(len(event_list), events["more"], len(mail_list), mails["more"],
                                            unread_mails, [(a, counts[a]) for a in ("trash", "archive", "read", "unread")])

    rows = [{"left": e["when"], "main": e["title"], "sub": "Event", "unread": False, "linkedin": False}
            for e in event_list]
    skipped = mail_actions.skipped_ids()     # left off the screen rows (the counts above stay as they are)
    row_mails = [m for m in mail_list if m["category"] == "main" and m.get("id") not in skipped]
    rows += [{"left": m["sender"], "main": m["subject"], "sub": "Mail", "unread": m["unread"],
              "linkedin": m["linkedin"]} for m in row_mails]
    if shown is not None:
        shown.extend(row_mails)
    view = {"type": "google_view", "kind": "summary", "title": "Today", "rows": rows, "note": note,
            "more": bool(events["more"] or mails["more"])}
    return spoken, view


def _state():
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {}
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def due_today():
    """True when today's summary has not been said or shown yet."""
    return _state().get("shown") != date.today().isoformat()


def mark_shown():
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = STATE_FILE.with_name(STATE_FILE.name + ".tmp")
    temporary.write_text(json.dumps({"shown": date.today().isoformat()}), encoding="utf-8")
    os.replace(temporary, STATE_FILE)
