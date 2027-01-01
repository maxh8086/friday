"""
The spoken commands for the mail first look and the mail cleanup switch (voice_mail_actions spec, 2027-01-01).

Whole sentences only, in English, Hindi and Hinglish; "Friday" in front and "please" are fine. A request that is not one
of these is an ordinary request (command returns None). The server decides what each command does; this module only
recognises the words and whether they were said in Hindi script.
"""

import re

import google_auth
import mail

HINDI = re.compile(r"[\u0900-\u097F]")
MAIL = r"(?:mails?|emails?|मेल|ईमेल)"
THEIR = r"(?:their|unka|unke|unki|उनका|उनके|उनकी)"
THESE = r"(?:these|ye|yeh|in|ये|इन)"

# (name, whole-sentence pattern). Patterns match the cleaned sentence: lower case, no "Friday", no final punctuation.
PATTERNS = (
    ("save", re.compile(r"save my (?:mails?|emails?) choices"
                        r"|(?:mere )?(?:mail|email)s? (?:ke )?(?:choices|chunav|chunaav) save karo"
                        r"|(?:मेरे? )?(?:मेल|ईमेल) के (?:चुनाव|विकल्प) सेव करो")),
    ("trash", re.compile(rf"trash {THEIR} {MAIL} now"
                         rf"|{THEIR} {MAIL} (?:now|abhi|अभी) (?:trash|ट्रैश) (?:karo|करो)"
                         rf"|(?:trash|ट्रैश) (?:karo|करो) {THEIR} {MAIL} (?:now|abhi|अभी)")),
    ("archive", re.compile(rf"archive {THEIR} {MAIL} now"
                           rf"|{THEIR} {MAIL} (?:now|abhi|अभी) (?:archive|आर्काइव) (?:karo|करो)"
                           rf"|(?:archive|आर्काइव) (?:karo|करो) {THEIR} {MAIL} (?:now|abhi|अभी)")),
    ("cleanup_on", re.compile(r"turn (?:on )?mail cleanup on"
                              r"|turn on mail cleanup"
                              r"|mail cleanup (?:on|chalu|shuru) karo"
                              r"|मेल क्लीनअप (?:चालू|शुरू) करो")),
    ("cleanup_off", re.compile(r"turn (?:off )?mail cleanup off"
                               r"|turn off mail cleanup"
                               r"|mail cleanup (?:off|band) karo"
                               r"|मेल क्लीनअप बंद करो")),
)


# "these mails now": the first look's trash and archive only (the same word orders as "their", with "now" required).
# command(text, these=True) takes them; the server asks for them only while the first look is open on a personal computer.
THESE_PATTERNS = (
    ("trash", re.compile(rf"trash {THESE} {MAIL} now"
                         rf"|{THESE} {MAIL} (?:now|abhi|अभी) (?:trash|ट्रैश) (?:karo|करो)"
                         rf"|(?:trash|ट्रैश) (?:karo|करो) {THESE} {MAIL} (?:now|abhi|अभी)")),
    ("archive", re.compile(rf"archive {THESE} {MAIL} now"
                           rf"|{THESE} {MAIL} (?:now|abhi|अभी) (?:archive|आर्काइव) (?:karo|करो)"
                           rf"|(?:archive|आर्काइव) (?:karo|करो) {THESE} {MAIL} (?:now|abhi|अभी)")),
)


# Undo of the mail changes: the English forms are mail's own (mail._UNDO_TODAY, mail._UNDO_LAST); these add Hindi and
# Hinglish. Each asks yes or no with the count first (server.py), so nothing is put back by the words alone.
UNDO_PATTERNS = (
    ("today", tuple(mail._UNDO_TODAY) + (re.compile(
        r"आज के (?:सारे |सभी )?(?:मेल )?बदलाव वापस करो"
        r"|aaj ke (?:sare |sabhi )?(?:mail |mail ke )?(?:changes|cleanup|badlav) undo karo"
        r"|undo aaj ke (?:changes|cleanup|badlav)"),)),
    ("last", tuple(mail._UNDO_LAST) + (re.compile(
        r"पिछला (?:मेल )?बदलाव वापस करो"
        r"|पिछली कार्रवाई वापस करो"
        r"|(?:last|pichla|pichli) (?:action|change|badlav|kaam) undo karo"
        r"|undo (?:last|pichla) (?:action|change|badlav)"),)),
)


def _clean(text):
    t = re.sub(r"^friday[ ,]+", "", google_auth.tidy_request(text or ""))
    return t.strip()


def undo_command(text):
    """("today" or "last", hindi) for a whole-sentence request to put the mail changes back, else None."""
    t = _clean(text)
    if not t:
        return None
    for scope, patterns in UNDO_PATTERNS:
        if any(pattern.fullmatch(t) for pattern in patterns):
            return scope, HINDI.search(t) is not None
    return None


def command(text, these=False):
    """(name, hindi) for one of the five commands, else None. hindi is True when the sentence is in Hindi script.
    these=True also takes the "these mails now" trash and archive (THESE_PATTERNS)."""
    t = _clean(text)
    if not t:
        return None
    patterns = PATTERNS + (THESE_PATTERNS if these else ())
    for name, pattern in patterns:
        if pattern.fullmatch(t):
            return name, HINDI.search(t) is not None
    return None
