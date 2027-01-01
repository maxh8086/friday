"""
The spoken commands for the mail first look and the mail cleanup switch (voice_mail_actions spec, 2027-01-01).

Whole sentences only, in English, Hindi and Hinglish; "Friday" in front and "please" are fine. A request that is not one
of these is an ordinary request (command returns None). The server decides what each command does; this module only
recognises the words and whether they were said in Hindi script.
"""

import re

import google_auth

HINDI = re.compile(r"[\u0900-\u097F]")
MAIL = r"(?:mails?|emails?|मेल|ईमेल)"
THEIR = r"(?:their|unka|unke|unki|उनका|उनके|उनकी)"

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


def _clean(text):
    t = re.sub(r"^friday[ ,]+", "", google_auth.tidy_request(text or ""))
    return t.strip()


def command(text):
    """(name, hindi) for one of the five commands, else None. hindi is True when the sentence is in Hindi script."""
    t = _clean(text)
    if not t:
        return None
    for name, pattern in PATTERNS:
        if pattern.fullmatch(t):
            return name, HINDI.search(t) is not None
    return None
