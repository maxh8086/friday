"""
Mail from Google (mail.py): recognises a mail request (the inbox, LinkedIn mail, a review, an undo), lists mail for the
HUD table, and says the counts aloud. Senders and subjects go to the HUD (and, for mail the sorting rules cannot place, to the
local model: mail_groups.py), never to Claude, ChatGPT, the request log or
the store. The sender and subject are saved in memory.db (mail_habits.py), never the body. Changing mail is in mail_actions.py and google_auth.post(); this module only reads.
"""

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.header import decode_header, make_header
from email.utils import parseaddr
from urllib.parse import quote

import google_auth
import hindi_replies

LIST_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
MAX_MAILS = 50
WORKERS = 8
OTHER_DAYS = ("tomorrow", "yesterday", "this week", "next week")
FILTERS = ("today", "all", "unread", "linkedin", "social", "social_only", "promotions", "other", "search")
# the new HUD's categories; "social" above stays promotions and social together (the old page and "clean up")
CATEGORIES = (("all", "All"), ("social_only", "Social"), ("promotions", "Promotions"), ("other", "Other"))
SEARCH_LIMIT = 100
PROTECTED_SUBJECT = re.compile(r"receipt|invoice|payment|bank|statement|\btax\b|security|password|verification|"
                               r"one-time|\botp\b", re.I)
PROTECTED_LINKEDIN = re.compile(r"comment|repl(?:y|ies)|mention|message|connect|invit", re.I)
PROTECTED_LINKEDIN_SENDER = re.compile(r"invitations|messaging|inmail|hit-reply", re.I)

_DAY = r"(?: (?:for )?(?P<day>today|tomorrow|yesterday|this week|next week))?"
_REVIEW = [re.compile(p) for p in (
    r"(?:clean up|review|sort|archive|delete) (?:my|the) (?:mail|mails|inbox|email|emails)",
    r"meri mail saaf karo",
    r"मेरे मेल साफ़ करो",
)]
_REVIEW_SOCIAL = [re.compile(p) for p in (
    r"(?:delete|clean up|remove) (?:my |all my |the )?(?:promotional|promotions|promotion|social media|social)"
    r"(?: mails?| emails?)?",
)]
_UNDO_TODAY = [re.compile(r"undo (?:today'?s|today)(?: (?:cleanup|clean up|mail|mails|changes|actions))?")]
_UNDO_LAST = [re.compile(r"undo (?:the )?(?:last |latest )?(?:mail )?(?:action|cleanup|clean up|change)")]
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
    r"(?:show|check|read|see) (?:me )?(?:my|the) latest (?:mail|mails|email|emails)",
    r"what (?:mail|mails|email|emails) did i get",
    r"mail check karo",
)]


def request_kind(text):
    """"review" (clean up the mail), "review_social" (the promotions and social mail), "undo_today", "undo_last",
    "linkedin" (LinkedIn mail in the inbox), "today" (the inbox today), "other_day" for another day, else None."""
    t = google_auth.tidy_request(text)
    for patterns, kind in ((_REVIEW, "review"), (_REVIEW_SOCIAL, "review_social"), (_UNDO_TODAY, "undo_today"),
                           (_UNDO_LAST, "undo_last"), (_LINKEDIN, "linkedin"), (_MAIL, "today")):
        for pattern in patterns:
            match = pattern.fullmatch(t)
            if match:
                if kind in ("linkedin", "today") and match.group("day") in OTHER_DAYS:
                    return "other_day"
                return kind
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


def _seconds(milliseconds):
    """Gmail's internalDate (milliseconds as a string) as seconds; 0 when it is missing or not a number."""
    try:
        return float(milliseconds) / 1000
    except (TypeError, ValueError):
        return 0.0


def fetch(mail_id):
    """One mail's metadata (sender, subject, labels, arrival time). Friday reads the headers only, never the body."""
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
        "thread": data.get("threadId") if isinstance(data.get("threadId"), str) else mail_id,
        "sender": _clean(name or address, 100) or "(no sender)",
        "address": address.lower(),
        "subject": _clean(_decode(headers.get("subject", "")), 200) or "(no subject)",
        "unread": "UNREAD" in labels,
        "inbox": "INBOX" in labels,
        "starred": "STARRED" in labels,
        "important": "IMPORTANT" in labels,
        "category": category,
        "linkedin": domain == "linkedin.com" or domain.endswith(".linkedin.com"),
        "labels": list(labels),
        "received": _seconds(data.get("internalDate")),
    }


def _midnight_epoch(now):
    now = google_auth.naive_local(now) if now is not None else datetime.now()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return int(midnight.astimezone().timestamp())


def query_for(filter, query="", now=None):
    """The Gmail search for a filter. The words of a search are cleaned: no quotes, no backslashes, 100 characters."""
    if filter == "today":
        return f"in:inbox after:{_midnight_epoch(now)}"
    if filter == "all":
        return "in:inbox"
    if filter == "unread":
        return "in:inbox is:unread"
    if filter == "linkedin":
        return "in:inbox from:linkedin.com"
    if filter == "social":
        return "in:inbox {category:promotions category:social}"
    if filter == "social_only":
        return "in:inbox {category:social from:linkedin.com}"
    if filter == "promotions":
        return "in:inbox category:promotions -from:linkedin.com"
    if filter == "other":
        return "in:inbox -category:social -category:promotions -from:linkedin.com"
    if filter == "search":
        words = re.sub(r"[\"\\]", "", query or "").strip()[:SEARCH_LIMIT].strip()
        return f'in:inbox "{words}"' if words else "in:inbox"
    raise ValueError("unknown mail filter")


def _ids_of(listing):
    return [item["id"] for item in listing.get("messages") or []
            if isinstance(item, dict) and isinstance(item.get("id"), str)]


def page(filter, query="", token=None, now=None):
    """One page of mail for a filter: {"mails": [...], "next": token or None}. One list call, then one metadata call
    per mail (in parallel, the order kept)."""
    params = [("q", query_for(filter, query, now)), ("maxResults", str(MAX_MAILS))]
    if token:
        params.append(("pageToken", token))
    listing = google_auth.api(LIST_URL, params)
    ids = _ids_of(listing)
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        mails = list(pool.map(fetch, ids))
    return {"mails": mails, "next": listing.get("nextPageToken") or None}


def ids(filter, query="", limit=1000, now=None):
    """The ids of every mail the filter matches, up to limit: (ids, capped). Ids only, 500 to a list call."""
    found, token = [], None
    q = query_for(filter, query, now)
    while True:
        params = [("q", q), ("maxResults", "500")]
        if token:
            params.append(("pageToken", token))
        listing = google_auth.api(LIST_URL, params)
        found.extend(_ids_of(listing))
        token = listing.get("nextPageToken") or None
        if not token or len(found) >= limit:
            break
    capped = len(found) > limit or (len(found) >= limit and bool(token))
    return found[:limit], capped


def _count(q, limit=1000):
    """How many mails a search matches, up to limit: (count, capped). Ids only; no sender, subject or text is read."""
    found, token = 0, None
    while True:
        params = [("q", q), ("maxResults", "500")]
        if token:
            params.append(("pageToken", token))
        listing = google_auth.api(LIST_URL, params)
        found += len(_ids_of(listing))
        token = listing.get("nextPageToken") or None
        if not token or found >= limit:
            break
    return min(found, limit), bool(token) or found > limit


def counts():
    """Inbox totals per category for the HUD's mail tile: two id-only searches each (all, and unread)."""
    queries = [q for key, _ in CATEGORIES for q in (query_for(key), query_for(key) + " is:unread")]
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        got = list(pool.map(_count, queries))
    rows = []
    for i, (key, label) in enumerate(CATEGORIES):
        (total, capped), (unread, _) = got[2 * i], got[2 * i + 1]
        rows.append({"key": key, "label": label, "total": total, "read": max(total - unread, 0),
                     "unread": unread, "capped": capped})
    return rows


def replied_threads():
    """The thread ids of mail Friday's user sent in the last year (ids only, at most 2000 mails)."""
    threads, token, seen = set(), None, 0
    while True:
        params = [("q", "in:sent newer_than:1y"), ("maxResults", "500")]
        if token:
            params.append(("pageToken", token))
        listing = google_auth.api(LIST_URL, params)
        for item in listing.get("messages") or []:
            if isinstance(item, dict) and isinstance(item.get("threadId"), str):
                threads.add(item["threadId"])
            seen += 1
        token = listing.get("nextPageToken") or None
        if not token or seen >= 2000:
            break
    return threads


def protection(mail_row, replied):
    """Why a mail is protected ("" when it is not): "starred", "marked important", "you replied" (its thread), "bill
    or security", or "LinkedIn" (comments, replies, mentions, messages, invitations). "all in this filter" never trashes
    protected mail."""
    if mail_row.get("starred"):
        return "starred"
    if mail_row.get("important"):
        return "marked important"
    if mail_row.get("thread") in replied:
        return "you replied"
    subject = mail_row.get("subject") or ""
    if PROTECTED_SUBJECT.search(subject):
        return "bill or security"
    if not mail_row.get("linkedin"):
        return ""
    local_part = (mail_row.get("address") or "").partition("@")[0]
    if PROTECTED_LINKEDIN.search(subject) or PROTECTED_LINKEDIN_SENDER.search(local_part):
        return "LinkedIn"
    return ""


def protected(mail_row, replied):
    """True for mail "all in this filter" never trashes (see protection)."""
    return bool(protection(mail_row, replied))


# Mail about money due, a renewal, an account, a ticket, support, an order, a course or a job reply. Subject words only,
# English, Hindi (Devanagari) and Hinglish, whole words, any case. Kinds are tried in this order: "Premium due" is a
# reminder, "Offer letter" a job reply, "Renew now, 10% off your premium" a payment.
_EDGE = r"A-Za-z0-9\u0900-\u0963\u0966-\u097F"   # not the danda full stops
_KEEPING = (
    ("reminder", ("due", "renewal", "expiry", "last date", "appointment", "नवीनीकरण", "बकाया", "देय", "समाप्ति",
                  "आखिरी तारीख", "अपॉइंटमेंट", "akhiri tarikh")),
    ("payment", ("premium", "receipt", "invoice", "emi", "paid", "refund", "payment", "भुगतान", "प्रीमियम", "रसीद",
                 "चालान", "ईएमआई", "पेमेंट", "bhugtan", "rasid", "challan")),
    ("account", ("policy", "claim", "statement", "contract note", "security", "otp", "kyc", "पॉलिसी", "दावा",
                 "स्टेटमेंट", "सुरक्षा", "ओटीपी", "केवाईसी", "suraksha")),
    ("ticket", ("pnr", "booking", "e-ticket", "itinerary", "boarding pass", "बुकिंग", "बोर्डिंग पास",
                "यात्रा विवरण")),
    ("support", ("ticket number", "complaint", "your case", "case number", "case id", "your request", "शिकायत",
                 "टिकट नंबर", "आपका अनुरोध", "shikayat")),
    ("order", ("order", "shipped", "out for delivery", "delivered", "return", "ऑर्डर", "शिप", "डिलीवर", "डिलीवरी",
               "वापसी")),
    ("learning", ("enrolment", "enrollment", "class schedule", "class timetable", "assignment", "certificate",
                  "नामांकन", "असाइनमेंट", "सर्टिफिकेट")),
    ("job reply", ("interview", "your application", "shortlisted", "offer letter", "इंटरव्यू", "साक्षात्कार",
                   "आवेदन", "शॉर्टलिस्ट", "नियुक्ति पत्र")),
)
_KEEPING_PATTERNS = [(kind, [re.compile(rf"(?<![{_EDGE}]){re.escape(term)}s?(?![{_EDGE}])", re.IGNORECASE)
                             for term in terms]) for kind, terms in _KEEPING]


def keeping_reason(mail_row):
    """The kind of mail that a rule or a bulk button keeps ("payment", "reminder", "account", "ticket", "support",
    "order", "learning", "job reply"), or "" for any other mail, such as an offer. Reads the subject only."""
    subject = str((mail_row or {}).get("subject") or "")
    for kind, patterns in _KEEPING_PATTERNS:
        if any(pattern.search(subject) for pattern in patterns):
            return kind
    return ""


KEEPING_KINDS = tuple(kind for kind, _terms in _KEEPING)
VALID_KINDS = KEEPING_KINDS + ("offer", "other")
_OFFER_TERMS = ("offer", "sale", "discount", "coupon", "voucher", "promo", "promo code", "deal", "clearance",
                "cashback", "flash sale", "mega sale", "ऑफ़र", "ऑफर", "सेल", "छूट", "कूपन")
_OFFER_PATTERNS = [re.compile(rf"(?<![{_EDGE}]){re.escape(term)}s?(?![{_EDGE}])", re.IGNORECASE)
                   for term in _OFFER_TERMS] + [
    re.compile(rf"(?<![{_EDGE}])\d+\s*%\s*off(?![{_EDGE}])", re.IGNORECASE),
]


def classify_kind(mail_row):
    """Pure mail content classifier returning one of VALID_KINDS.
    Checks keeping_reason first; then explicit offer terms or promotions category; defaults safely to 'other'."""
    row = mail_row or {}
    reason = keeping_reason(row)
    if reason:
        return reason
    category = str(row.get("category") or "").lower()
    labels = set(row.get("labels") or ())
    subject = str(row.get("subject") or "")
    if category == "promotions" or "CATEGORY_PROMOTIONS" in labels:
        return "offer"
    if any(pattern.search(subject) for pattern in _OFFER_PATTERNS):
        return "offer"
    return "other"


def is_movable_kind(kind):
    """True only for explicit 'offer' mail; 'other' and all keeping kinds stay kept."""
    return kind == "offer"


def today(now=None):
    """Today's inbox mails as {"mails": [...], "more": bool}: one list call, then one metadata call per mail."""
    now = google_auth.naive_local(now) if now is not None else datetime.now()
    listing = google_auth.api(LIST_URL, [("q", f"in:inbox after:{_midnight_epoch(now)}"),
                                         ("maxResults", str(MAX_MAILS))])
    ids_found = _ids_of(listing)
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        mails = list(pool.map(fetch, ids_found))   # the order of the list is kept
    return {"mails": mails, "more": bool(listing.get("nextPageToken"))}


def spoken(result, hindi=False):
    """Counts only: never a sender or a subject. hindi=True gives the Hindi sentences."""
    if hindi:
        return hindi_replies.mail_spoken(result)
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


def linkedin_spoken(result, hindi=False):
    """The reply to a LinkedIn request: counts only; the mails themselves are on the screen."""
    if hindi:
        return hindi_replies.linkedin_spoken(result)
    mails = result.get("mails") or []
    tail = " I only looked at the newest 50 mails." if result.get("more") else ""
    if not mails:
        return "There is no LinkedIn mail in your inbox." + tail
    if len(mails) == 1:
        return "You have 1 LinkedIn mail in your inbox. It is on the screen." + tail
    return f"You have {len(mails)} LinkedIn mails in your inbox. They are on the screen." + tail
