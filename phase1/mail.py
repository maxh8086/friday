"""
Today's mail from Google (mail.py): recognises a mail request (the inbox, or LinkedIn mail), reads today's mails and
says the counts aloud. Senders and subjects go to the HUD only, never to a model, the request log or the store.
"""

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.header import decode_header, make_header
from email.utils import parseaddr
from urllib.parse import quote

import google_auth

LIST_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
MAX_MAILS = 50
WORKERS = 8
OTHER_DAYS = ("tomorrow", "yesterday", "this week", "next week")

_DAY = r"(?: (?:for )?(?P<day>today|tomorrow|yesterday|this week|next week))?"
_LINKEDIN = [re.compile(base + _DAY) for base in (
    r"(?:(?:show|check|read|see|open|any|do i have any) )?(?:me |my )?linkedin (?:mail|mails|email|emails)(?: dikhao| batao)?",
    r"लिंक्डइन के (?:मेल|ईमेल)(?: दिखाओ| बताओ)?",
)]
_MAIL = [re.compile(base + _DAY) for base in (
    r"(?:check|read|show|open|see) (?:my|the|all my) (?:mail|mails|email|emails|e-mail|e-mails|gmail|inbox)",
    r"(?:do i have any|any) (?:new |unread )?(?:mail|mails|email|emails)(?: for me)?",
    r"(?:any|do i have any|have i got any|did i get any) (?:new |unread )?(?:mail|mails|email|emails)",
    r"what'?s in my inbox",
    r"how many (?:new |unread )?(?:mail|mails|email|emails) do i have",
    r"(?:meri|mere) (?:mail|mails|email|emails)(?: dikhao| batao)?",
    r"koi (?:naya |nayi |new )?(?:mail|mails|email|emails)(?: hai| hain)?(?: kya)?",
    r"मेरे (?:ईमेल|मेल)(?: दिखाओ| बताओ)?",
    r"कोई नया (?:मेल|ईमेल)(?: आया है)?(?: क्या)?",
)]


def request_kind(text):
    """"linkedin" for LinkedIn mail, "today" for the inbox, "other_day" for another day, else None."""
    t = google_auth.tidy_request(text)
    for patterns, kind in ((_LINKEDIN, "linkedin"), (_MAIL, "today")):
        for pattern in patterns:
            match = pattern.fullmatch(t)
            if match:
                return "other_day" if match.group("day") in OTHER_DAYS else kind
    return None


def _clean(text, limit):
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", text)).strip()[:limit]


def _decode(value):
    if not isinstance(value, str):
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:   # a malformed encoded word: the text is kept as it came
        return value


def _fetch(mail_id):
    data = google_auth.api(f"{LIST_URL}/{quote(mail_id, safe='')}",
                           [("format", "metadata"), ("metadataHeaders", "From"), ("metadataHeaders", "Subject")])
    payload = data.get("payload") if isinstance(data.get("payload"), dict) else {}
    headers = {}
    for item in payload.get("headers") or []:
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            headers.setdefault(item["name"].lower(), item.get("value"))
    name, address = parseaddr(_decode(headers.get("from", "")))
    domain = address.rpartition("@")[2].lower()
    labels = data.get("labelIds") or []
    if "CATEGORY_PROMOTIONS" in labels:
        category = "promotions"
    elif "CATEGORY_SOCIAL" in labels:
        category = "social"
    else:
        category = "main"
    return {
        "id": mail_id,
        "sender": _clean(name or address, 100) or "(no sender)",
        "subject": _clean(_decode(headers.get("subject", "")), 200) or "(no subject)",
        "unread": "UNREAD" in labels,
        "category": category,
        "linkedin": domain == "linkedin.com" or domain.endswith(".linkedin.com"),
    }


def today(now=None):
    """Today's inbox mails as {"mails": [...], "more": bool}: one list call, then one metadata call per mail."""
    now = google_auth.naive_local(now) if now is not None else datetime.now()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    epoch = int(midnight.astimezone().timestamp())
    listing = google_auth.api(LIST_URL, [("q", f"in:inbox after:{epoch}"), ("maxResults", str(MAX_MAILS))])
    ids = [item["id"] for item in listing.get("messages") or []
           if isinstance(item, dict) and isinstance(item.get("id"), str)]
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        mails = list(pool.map(_fetch, ids))   # the order of the list is kept
    return {"mails": mails, "more": bool(listing.get("nextPageToken"))}


def spoken(result):
    """Counts only: never a sender or a subject."""
    mails = result.get("mails") or []
    more = bool(result.get("more"))
    if not mails and not more:
        return "There is no mail in your inbox today."
    count = "more than 50 mails" if more else f"{len(mails)} mail" + ("" if len(mails) == 1 else "s")
    unread = sum(1 for m in mails if m["unread"])
    social = sum(1 for m in mails if m["category"] in ("promotions", "social"))
    linkedin = sum(1 for m in mails if m["linkedin"])
    sentences = [f"You have {count} in your inbox today, {unread or 'none'} unread."]
    if social:
        sentences.append(f"{social} of them {'is' if social == 1 else 'are'} promotions or social.")
    sentences.append("The sender and subject are on the screen." if len(mails) == 1
                     else "Senders and subjects are on the screen.")
    if linkedin:
        sentences.append(f"{linkedin} {'is' if linkedin == 1 else 'are'} from LinkedIn. "
                         "Say show my LinkedIn mail to see them.")
    return " ".join(sentences)


def linkedin_spoken(result):
    """The reply to a LinkedIn request: counts only; the mails themselves are on the screen."""
    mails = result.get("mails") or []
    tail = " I only looked at the newest 50 mails." if result.get("more") else ""
    if not mails:
        return "There is no LinkedIn mail in your inbox today." + tail
    if len(mails) == 1:
        return "You have 1 LinkedIn mail today. It is on the screen." + tail
    return f"You have {len(mails)} LinkedIn mails today. They are on the screen." + tail
