"""
Titles that came from Google: the reminders copied from the Friday calendar (calendar_state's "foreign" list) and the
tasks added on Google (tasks_sync.json's "foreign" list). A turn that names one is stored local_only: it stays in the
screen and the local model's history, and brain.catch_up leaves it out of what Claude and ChatGPT are sent.
"""

import logging
import re

import calendar_state

log = logging.getLogger("friday")
FALLBACK = "reminder"           # the words given to an event with no summary: never matched


def titles():
    """Every title that came from Google, reminders and tasks."""
    found = set(calendar_state.load()["foreign"])
    import tasks                 # imported here: tasks reads the medicine list, which imports the router
    found.update(tasks.foreign_texts())
    return found


def mentions(text):
    """True when the text names a title that came from Google (whole words, any case). Never raises: a failure
    counts as a mention, so the turn stays out of what the engines are sent."""
    try:
        said = str(text or "")
        if not said.strip():
            return False
        for title in titles():
            words = title.strip()
            if not words or words.casefold() == FALLBACK:
                continue
            if re.search(rf"(?<!\w){re.escape(words)}(?!\w)", said, re.IGNORECASE):
                return True
        return False
    except Exception:
        log.warning("Could not check the Google titles; the turn is kept from the engines.")
        return True
