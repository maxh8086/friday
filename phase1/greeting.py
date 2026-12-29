"""
The greeting Friday gives at logon (server.py --logon): the time of day, then the question in Hindi.
Morning is 00:00 to 11:59, afternoon 12:00 to 16:59, evening 17:00 to 23:59. Never "night".
"""

from datetime import datetime

QUESTION = "आज का दिन आप कैसे आगे बढ़ाना चाहेंगे?"


def greeting(now: datetime, name: str = "") -> str:
    """The greeting, with the name after the time of day when there is one: "Good morning, Asha! ..."."""
    hour = now.hour
    if hour < 12:
        word = "Good morning"
    elif hour < 17:
        word = "Good afternoon"
    else:
        word = "Good evening"
    if name:
        return f"{word}, {name}! {QUESTION}"
    return f"{word}! {QUESTION}"
