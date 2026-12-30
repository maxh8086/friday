"""
The spoken or typed words that open and close private items, and the replies to them.

A phrase counts only when it is the whole sentence (no model is asked, and no other words are allowed). The
reply text is the same for the typed and the spoken request. These turns are shown but not stored.
"""

import re

import winhello

GATE = winhello.Gate()      # the one gate for the whole app: open for 5 minutes after a Windows Hello check

UNLOCK_PHRASES = {
    "unlock private items", "unlock private", "show private items",
    "प्राइवेट खोलो", "निजी जानकारी दिखाओ", "private kholo",
}
LOCK_PHRASES = {
    "lock private items", "lock private", "प्राइवेट बंद करो",
}

_TRAILING = re.compile(r"[\s.!?।]+$")

REPLIES = {
    ("unlock", "verified"): ("Private items are unlocked for 5 minutes.",
                             "निजी जानकारी 5 मिनट के लिए खुली है।"),
    ("unlock", "cancelled"): ("Private items stay locked.", "निजी जानकारी बंद ही रहेगी।"),
    ("unlock", "unavailable"): ("Windows Hello isn't available, so private items stay hidden.",
                                "Windows Hello उपलब्ध नहीं है, इसलिए निजी जानकारी बंद रहेगी।"),
    ("lock", "locked"): ("Private items are locked.", "निजी जानकारी बंद कर दी है।"),
}


PROMPT = "Friday: check your identity to open private items."
WHAT = {"trash": "moved to Trash", "archive": "archived", "read": "marked read",
        "unread": "marked unread", "skip": "skipped"}
MAX_SENDER = 40


def what_for(action, label=None):
    """The words for a mail change in an action line: 'tagged {label}' for a tag, otherwise the WHAT wording."""
    if action == "tag":
        return f"tagged {label}"
    return WHAT.get(action, action)


def clean_sender(sender):
    """The sender as an action line shows it: control characters and newlines removed, at most 40 characters."""
    text = "".join(ch if ch.isprintable() else " " for ch in str(sender or ""))
    return " ".join(text.split())[:MAX_SENDER].rstrip()


def action_text(what, count, sender=None):
    """The line for a mail change. None when nothing was changed. One mail names its sender; several name no one."""
    if count <= 0:
        return None
    if count == 1:
        name = clean_sender(sender)
        return f"Mail from {name}: {what}." if name else f"1 mail: {what}."
    return f"{count} mails: {what}."


def undo_text(count):
    """The line for an undo, which knows only the count."""
    if count <= 0:
        return None
    return f"{count} mail{'s' if count != 1 else ''}: undone."


def locked_note(hindi=False):
    """Added to a reply when private facts or turns were left out of it while the gate is closed."""
    if hindi:
        return ' कुछ निजी जानकारी बंद है। "प्राइवेट खोलो" कहिए।'
    return ' Some private items are locked. Say "unlock private items".'


def phrase(text):
    """'unlock', 'lock', or None when the whole sentence is not one of the phrases."""
    cleaned = _TRAILING.sub("", " ".join(str(text or "").split()).lower())
    if cleaned in UNLOCK_PHRASES:
        return "unlock"
    if cleaned in LOCK_PHRASES:
        return "lock"
    return None


def reply(kind, result, hindi=False):
    """The text to show for an unlock or lock, given the result (verified, cancelled, unavailable or locked)."""
    english, in_hindi = REPLIES[(kind, result)]
    return in_hindi if hindi else english
