"""
The check-first offer: an unclear mail or calendar question gets "I last checked your mail 40 minutes ago. Shall I check
now?" with Yes and No, instead of a model that cannot see the mail (see docs/design/2026-12-29-check-first-offer-design.md).

Fixed patterns and fixed sentences only. This module reads and calls nothing, and no model decides: the server asks
match() after the fixed commands and before the intent picker (server.py, Friday._check_offer). When unsure, match()
returns None, so a missed offer costs a rephrase and a wrong one does not interrupt. Pure functions, no I/O.
"""

import re
import time
from typing import NamedTuple, Optional

import google_auth

MAX_CHARS = 120        # a longer request is a sentence of its own: never offered

# Wordings that ask what a mail says, or ask for an action or an explanation: never offered (they go on as today).
NEVER = re.compile(
    r"^(?:write|draft|compose|send|schedule|remind|book|set|cancel|delete|archive|trash|mark|forward|create|add|move|"
    r"make|explain|read|show|open|how|why|what is|what's a|what's an|what are|can you|could you|should i)\b"
    r"|\b(?:explain|says?|said|tell me|summari[sz]e|draft|reply to|way to|a way|tips?|how to|writing|app)\b")

# A day other than today: a mail question naming one gets no offer; a calendar one gets the "today only" line.
OTHER_DAY = re.compile(
    r"\b(?:yesterday|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday|weekend|"
    r"(?:next|last) (?:week|month))\b")

# What may follow a calendar question's head: a time of day or day, not some other subject ("am I busy with mail").
TIME = (r"(?:on|at|by|around|this|for|today|tonight|tomorrow|yesterday|in|after|before|later|now|morning|evening|"
        r"afternoon|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b")
CALENDAR = re.compile(
    r"^(?:am i (?:busy|free)"
    r"|do i have (?:time|a free (?:slot|time)|any (?:meetings?|appointments?)|a (?:meeting|appointment))"
    r"|is there (?:a |any )?(?:meetings?|appointments?|events?)(?: for me)?"
    r"|when is my (?:next )?(?:meeting|appointment|call))"
    r"(?: (?P<when>" + TIME + r".*))?$")

# Mail named with no sender or word.
MAIL_NO_WORD = re.compile(
    r"^(?:is there|are there|any|anything|do i have|did i get|did i receive|have i got|is anything|any new)\b"
    r".*\b(?:mails?|emails?|e-mails?|inbox)\b")
MAIL_DEVANAGARI = re.compile(r"^(?:क्या|कोई)")          # the Hindi form: मेल or ईमेल anywhere in the question
MAIL_KOI = re.compile(r"^(?:(?P<who>[a-z]+) se )?koi\b.*\b(?:mails?|emails?)\b")            # "bank se koi mail aaya"

# Mail with a sender or a word: "anything from the bank", "did Sam reply", "heard from Sam".
NAME = r"(?P<who>[a-z][a-z'\-]*(?: [a-z][a-z'\-]*)?)"     # one or two ASCII words; Devanagari names have no search word
MAIL_FROM = re.compile(r"^(?:anything|any mail|any mails|any emails?|any reply|anything new|any news) from "
                       r"(?:the |my |a |an )?" + NAME + r"(?: in (?:my |the )?(?:mail|mails|email|emails|inbox))?$")
# only "did Sam reply / write / send anything": words after it make it a question about something else
MAIL_DID = re.compile(r"^did " + NAME + r" (?:reply|write|send|mail|email|respond|message)"
                      r"(?: (?:back|me|to me|anything|yet|today|at all|a (?:mail|reply|message)|any (?:mails?|replies|reply)))*$")
MAIL_HEARD = re.compile(r"^heard from (?:the |my |a |an )?" + NAME + r"$")
PRONOUNS = frozenset({"you", "he", "she", "they", "it", "i", "we", "someone", "anyone", "everyone", "nobody",
                      "anybody", "somebody", "this", "that", "my", "me", "him", "her", "them", "who", "there", "one"})
ARTICLE = re.compile(r"^(?:the|my|a|an) ")


class Offer(NamedTuple):
    service: str        # "mail" or "calendar"
    word: str           # the sender or word to search for; "" for none
    other_day: bool     # a calendar question about another day: the "today only" line, no question


def _cleaned(who):
    """The sender or word without a leading article, or '' when it is a pronoun."""
    who = ARTICLE.sub("", who or "").strip()
    return "" if any(part in PRONOUNS for part in who.split()) else who


def _mail(low):
    """(who) for a mail question ('' for no word), or None when the question is not about mail."""
    for pattern in (MAIL_FROM, MAIL_DID, MAIL_HEARD):
        found = pattern.match(low)
        if found:
            who = _cleaned(found.group("who"))
            return who if who else None      # a pronoun ("did you reply") is never offered
    found = MAIL_KOI.match(low)
    if found:
        raw = found.group("who")
        if raw is None:
            return ""
        return _cleaned(raw) or None      # "did"-style pronouns: never offered
    if MAIL_NO_WORD.match(low) or (MAIL_DEVANAGARI.match(low) and re.search("मेल|ईमेल", low)):
        return ""
    return None


def _word(text, who):
    """The sender or word as the user wrote it (capitals kept for the search)."""
    if not who or not who.isascii():
        return ""
    found = re.search(r"\b" + re.escape(who) + r"\b", text, re.IGNORECASE)
    return found.group(0) if found else who


def match(text: str) -> Optional[Offer]:
    """The offer for an unclear mail or calendar question, or None (the request goes on as before)."""
    if not text or len(text) > MAX_CHARS:
        return None
    low = google_auth.tidy_request(re.sub(r"^friday[ ,]+", "", text.strip(), flags=re.IGNORECASE))
    if not low or NEVER.search(low):
        return None
    who = _mail(low)
    if who is not None:
        if OTHER_DAY.search(low):
            return None
        return Offer("mail", _word(text, who), False)
    found = CALENDAR.match(low)
    if found:
        return Offer("calendar", "", bool(OTHER_DAY.search(low)))
    return None


WEEKDAYS_HI = ("सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार")
MONTHS_HI = ("जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर")


def ago(checked, now, hindi=False):
    """How long ago the last read was, in plain words; None when it was never read."""
    if checked is None:
        return None
    delta = now - checked
    if delta < 60:
        return "अभी-अभी" if hindi else "just now"
    if delta < 3600:
        minutes = int(delta // 60)
        if hindi:
            return f"{minutes} मिनट पहले"
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    if delta < 86400:
        hours = int(delta // 3600)
        if hindi:
            return f"{hours} घंटे पहले"
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    moment = time.localtime(checked)
    if delta < 7 * 86400:
        return f"{WEEKDAYS_HI[moment.tm_wday]} को" if hindi else f"on {time.strftime('%A', moment)}"
    if hindi:
        return f"{moment.tm_mday} {MONTHS_HI[moment.tm_mon - 1]} को"
    return f"on {moment.tm_mday} {time.strftime('%B', moment)}"


def question(service, checked, now, hindi):
    """"I last checked your mail 40 minutes ago. Shall I check now?" (or the never-checked line)."""
    when = ago(checked, now, hindi)
    if hindi:
        noun = "मेल" if service == "mail" else "कैलेंडर"
        if when is None:
            return f"मैंने अभी तक आपका {noun} नहीं देखा। अभी देखूँ?"
        return f"मैंने आपका {noun} {when} देखा था। अभी देखूँ?"
    if when is None:
        return f"I haven't checked your {service} yet. Shall I check now?"
    return f"I last checked your {service} {when}. Shall I check now?"


def found_line(word, count, more, hindi):
    """The reply after a yes to a sender or word search: how many mails, and that they are on the screen."""
    if hindi:
        where = f'"{word}" के लिए ' if word else ""
        if count == 0:
            return f"{where}आपके इनबॉक्स में कोई मेल नहीं मिला।"
        number = f"{count} से ज़्यादा" if more else str(count)
        return f"{where}आपके इनबॉक्स में {number} मेल मिले। वे स्क्रीन पर हैं।"
    where = f' for "{word}"' if word else ""
    if count == 0:
        return f"I found no mail in your inbox{where}."
    noun = "mail" if count == 1 and not more else "mails"
    number = f"more than {count} {noun}" if more else f"{count} {noun}"
    return f"I found {number} in your inbox{where}. They're on the screen."


def declined(hindi):
    """The answer to No, or to nothing said in 30 seconds."""
    return "ठीक है।" if hindi else "Okay."


CALENDAR_DAY = "I can only read today's calendar for now."
CALENDAR_DAY_HI = "मैं अभी केवल आज का कैलेंडर पढ़ सकता हूँ।"
