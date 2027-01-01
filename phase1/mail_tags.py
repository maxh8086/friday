"""
Sender tags (mail_tags.py): what you want done with one sender's mail ("To do") and what must not be done to it ("Not
to do"). A tag is trash, archive, ftag:<key>, label:<Gmail label id> or note:<text>; a note moves and keeps nothing.
Tags belong to one sender address and are stored by kb_store.set_sender_tags. Pure: no Google, no database, no model.

A row is (col, tag, state): col is "do" or "not"; state is "on" (your tag, or an accepted suggestion), "off" (a default
you overrode) or "refused" (a rejected suggestion). Made-up examples only in the tests.
"""

import re

COLS = ("do", "not")
STATES = ("on", "off", "refused")
ACTIONS = ("trash", "archive", "summarize_trash", "summarize_archive")
NOTE_MAX = 60
_FTAG_KEY = re.compile(r"^[a-z0-9_-]+$")


def _note(text):
    """The note text, stripped, single-spaced and cut to NOTE_MAX; "" when nothing is left."""
    return " ".join(str(text).split())[:NOTE_MAX].strip()


def parse_tag(tag):
    """Parses a tag string into (kind, value) or None when unrecognized."""
    if not isinstance(tag, str):
        return None
    if tag in ACTIONS:
        return ("action", tag)
    if tag.startswith("label:"):
        gid = tag[len("label:"):]
        return ("label", gid) if gid else None
    if tag.startswith("ftag:"):
        key = tag[len("ftag:"):].strip().lower()
        return ("ftag", key) if _FTAG_KEY.fullmatch(key) else None
    if tag.startswith("note:"):
        text = _note(tag[len("note:"):])
        return ("note", text) if text else None
    return None


def is_valid(tag, labels=(), friday_tags=None):
    """True when tag is a valid action, Gmail label:<id>, Friday ftag:<key>, or non-empty note:<text>."""
    if not isinstance(tag, str):
        return False
    if tag in ACTIONS:
        return True
    if tag.startswith("label:"):
        return tag[len("label:"):] in labels
    if tag.startswith("ftag:"):
        key = tag[len("ftag:"):]
        if not _FTAG_KEY.fullmatch(key):
            return False
        return True if friday_tags is None else key in friday_tags
    return tag.startswith("note:") and bool(_note(tag[len("note:"):]))


def _valid_tag(tag, labels, friday_tags=None):
    return is_valid(tag, labels, friday_tags)


def clean(tags, labels, friday_tags=None):
    """The valid (col, tag, state) rows of tags. Unknown column, state or tag is dropped; label:<id> needs the id in
    labels (a label id or a dict of them); ftag:<key> is normalized to lowercase slug and checked against friday_tags
    when provided; a note is cleaned by _note. One row per column and tag: the first is kept.
    A tag that is "on" in both columns keeps only its "not" row."""
    out, seen = [], set()
    for col, tag, state in tags:
        if col not in COLS or state not in STATES or not isinstance(tag, str):
            continue
        if tag.startswith("note:"):
            text = _note(tag[len("note:"):])
            tag = "note:" + text if text else ""
        elif tag.startswith("ftag:"):
            key = tag[len("ftag:"):].strip().lower()
            tag = "ftag:" + key if _FTAG_KEY.fullmatch(key) else ""
        if not tag or not _valid_tag(tag, labels, friday_tags) or (col, tag) in seen:
            continue
        seen.add((col, tag))
        out.append((col, tag, state))
    blocked_on = {tag for col, tag, state in out if col == "not" and state == "on"}
    return [(col, tag, state) for col, tag, state in out if not (col == "do" and state == "on" and tag in blocked_on)]


def _matches(tag, action):
    if tag == action:
        return True
    return (action == "trash" and tag == "summarize_trash") or (action == "archive" and tag == "summarize_archive")


def blocked(tags, action):
    """True when "Not to do" holds this action for the sender: every bulk or automatic move of it is left out."""
    return any(col == "not" and _matches(tag, action) and state == "on" for col, tag, state in tags)


def wanted(tags, action):
    """True when "To do" holds this action for the sender."""
    return any(col == "do" and _matches(tag, action) and state == "on" for col, tag, state in tags)


def overridden(tags):
    """True when you overrode the default protection on trash: protected mail may be trashed or archived by the bulk
    buttons and your rules."""
    return any(col == "not" and tag == "trash" and state == "off" for col, tag, state in tags)
