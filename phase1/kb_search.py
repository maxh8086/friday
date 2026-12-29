"""
Memory lookup before a reply: the facts that belong in the prompt, as a short "Known facts" text.
Facts of the things named in the request come first, then word search. Whole lines only, within a budget.
"""

import logging
import sqlite3
from datetime import datetime

import kb_store
from kb_store import KBError

log = logging.getLogger("kb_search")

HEADER = "Known facts the user told you (use them only when they are relevant):"
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _saved(created_at):
    when = datetime.fromtimestamp(created_at)
    return f"{when.day} {MONTHS[when.month - 1]}"


def known_facts(text, open_only=False, budget=2400):
    """The "Known facts" text for this request, or "" when nothing relevant is saved or the memory cannot be read.
    Never more than budget characters, and never half a line."""
    try:
        facts = []
        for thing in kb_store.find_things(text):
            facts += kb_store.facts_about(thing, open_only=open_only)
        facts += kb_store.search(text, open_only=open_only)
    except (KBError, sqlite3.Error) as error:
        # No words from the request in the log: only the kind of error.
        log.warning("Memory lookup skipped (%s)", type(error).__name__)
        return ""

    lines, seen = [], set()
    for fact in facts:
        if fact.id in seen:
            continue
        seen.add(fact.id)
        note = " ".join(fact.note.split())
        candidate = f"- {note} (saved {_saved(fact.created_at)})"
        if len(HEADER) + 1 + sum(len(line) + 1 for line in lines) + len(candidate) > budget:
            break
        lines.append(candidate)
    if not lines:
        return ""
    return "\n".join([HEADER] + lines)
