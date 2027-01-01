"""Habit summaries (M5b): what you did with mail, your meetings and the things you asked about, for 7, 30, 90, 180 and
365 days. Code writes every sentence from the daily_count table; no model is imported here.

The summary is private: it is spoken only behind the Windows Hello gate that private facts use (server.py), it is stored
as a private turn, and it is never sent to Claude or ChatGPT. Nothing here writes to the word or meaning search tables,
so ask_memory never returns a summary."""

import json
import re
import time

import kb_store

PERIODS = (7, 30, 90, 180, 365)
DAY = 86400
MONTHS_KEPT_DAYS = 395          # a monthly copy is kept 13 months
DUE_SECONDS = 23 * 3600         # recompute at most once a day
TOP = 3

# Requests about tasks or study are never summaries, even when they name a period.
TASK_WORDS = re.compile(r"\b(?:task|tasks|study|studies|project|projects|homework|exam|exams)\b|पढ़ाई|प्रोजेक्ट|टास्क")
HABIT_WORDS = re.compile(r"\b(?:habits?|aadat|aadatein|aadaten|aadatien|aadato)\b|आदत")
WHAT_WORDS = re.compile(r"what did i do|what have i done|kya kiya|क्या किया")
HINDI = re.compile(r"[\u0900-\u097F]")

# A period as it is written: "30 days", "last 90 din", "this week", "इस हफ़्ते" (the Hindi forms match any spelling of हफ़्ते).
SPAN = re.compile(r"\d+\s*(?:days?|din|दिन|months?|mahine|mahino|महीने|महीना|years?|saal|साल)"
                  r"|this week|last week|this month|this year|this quarter|is hafte|is mahine|is saal|is quarter"
                  r"|pichle hafte|pichhle hafte|six months|one year|a year|seven days|thirty days|ninety days"
                  r"|इस\s+हफ\S*|पिछले\s+हफ\S*|इस\s+महीने|इस\s+साल|इस\s+तिमाही|छह\s+महीने|छः\s+महीने|एक\s+साल"
                  r"|सात\s+दिन|तीस\s+दिन|नब्बे\s+दिन|saat din|tees din|nabbe din|chhe mahine|chhah mahine|ek saal")

WORD_PERIODS = (
    (re.compile(r"this week|last week|is hafte|pichle hafte|pichhle hafte|seven days|saat din|इस\s+हफ|पिछले\s+हफ|सात दिन"), 7),
    (re.compile(r"this month|is mahine|इस\s+महीने|thirty days|tees din|तीस दिन"), 30),
    (re.compile(r"this quarter|is quarter|इस\s+तिमाही|ninety days|nabbe din|नब्बे दिन"), 90),
    (re.compile(r"six months|chhe mahine|chhah mahine|छह\s+महीने|छः\s+महीने"), 180),
    (re.compile(r"this year|is saal|इस\s+साल|one year|a year|ek saal|एक साल"), 365),
)

# Words a request may still have once its period is taken out; anything else (a name, a project) means it is not a
# summary request.
ALLOWED = frozenset("""what did i do have done my me mine mujhe meri mere mera maine main mene ne kya kiya ki ke ka ko
hai the for last past this in of show tell give batao dikhao habit habits aadat aadatein aadaten aadatien aadato
summary summarise summarize saar so far till now aaj tak is pichle pichhle mein
आदत आदतें आदतों बताओ दिखाओ पिछले इस मैंने क्या किया की के का मेरी मेरे मेरा बताइए सार""".split())


def should_count(text, secret, portfolio, medicine):
    """True when this request is counted (M5b, Task 4): a real request, and not a secret, portfolio or medicine turn."""
    return bool(str(text or "").strip()) and not (secret or portfolio or medicine)


def is_hindi(text):
    return bool(HINDI.search(str(text or "")))


def _period(text):
    """The period in days (one of PERIODS) that the text names, or None."""
    match = re.search(r"(\d+)\s*(?:days?|din|दिन)", text)
    if match:
        days = int(match.group(1))
        return days if days in PERIODS else None
    match = re.search(r"(\d+)\s*(?:months?|mahine|mahino|महीने|महीना)", text)
    if match:
        return {3: 90, 6: 180}.get(int(match.group(1)))
    match = re.search(r"(\d+)\s*(?:years?|saal|साल)", text)
    if match:
        return 365 if int(match.group(1)) == 1 else None
    for pattern, days in WORD_PERIODS:
        if pattern.search(text):
            return days
    return None


def request_days(text):
    """The period in days when the text asks for a habit summary ("what did I do this week?", "my habits for the last 30
    days", "पिछले 30 दिन की आदतें बताओ"), or None. Requests about tasks or study are never captured."""
    cleaned = re.sub(r"['’]", "", str(text or "").casefold())
    cleaned = " ".join(re.sub(r"[?!.,।:;]", " ", cleaned).split())
    if not cleaned or TASK_WORDS.search(cleaned):
        return None
    if not (HABIT_WORDS.search(cleaned) or WHAT_WORDS.search(cleaned)):
        return None
    days = _period(cleaned)
    if days is None:
        return None
    rest = SPAN.sub(" ", cleaned).split()
    if any(word not in ALLOWED for word in rest):
        return None
    return days


def _figures(days, now):
    """The figures for the period ending now (its days, today included), and the one before it."""
    end = kb_store._day(now)
    start = kb_store._day(now - (days - 1) * DAY)
    counting = kb_store.counting_since()
    current = kb_store.period_figures(start, end)
    before = None
    prev_start = kb_store._day(now - (2 * days - 1) * DAY)
    prev_end = kb_store._day(now - days * DAY)
    if counting is not None and counting <= prev_start:          # the data covers the period before
        previous = kb_store.period_figures(prev_start, prev_end)
        before = {"read": previous["mail"]["read"], "trash": previous["mail"]["trash"],
                  "archive": previous["mail"]["archive"], "meetings": previous["meetings"]["count"],
                  "asked": previous["asked_total"]}
    return current, before, counting, start, end


def build(days, now):
    """The summary of the last days days, from daily_count only. complete is False until the counting covers the whole
    period (state "since"); before is the period before, only when the data covers it (else None)."""
    current, before, counting, start, end = _figures(days, now)
    complete = counting is not None and counting <= start
    mail = current["mail"]
    return {"days": days, "complete": complete, "state": "full" if complete else "since", "since": counting,
            "from": start, "to": end,
            "mail": {"received": mail["received"], "read": mail["read"], "trash": mail["trash"],
                     "archive": mail["archive"], "top": mail["top"][:TOP], "by_category": mail["by_category"]},
            "meetings": {"count": current["meetings"]["count"], "with": current["meetings"]["with"][:TOP]},
            "asked": current["asked"][:TOP], "asked_total": current["asked_total"], "before": before}


def _names(names):
    return ", ".join(names)


def _plural(count, one, many):
    return f"{count} {one if count == 1 else many}"


def _top_category(by_category):
    """The category with the most mail that came in (ties: the name that sorts first), or None."""
    best = None
    for name, row in sorted(by_category.items()):
        if row["received"] and (best is None or row["received"] > by_category[best]["received"]):
            best = name
    return best


def text(data, hindi=False):
    """A few sentences, written by code from the figures. English or Hindi; names are kept as they are saved."""
    d, mail, meetings = data["days"], data["mail"], data["meetings"]
    top = [item["name"] for item in mail["top"]]
    category = _top_category(mail["by_category"])
    before = data["before"]
    parts = []
    if not hindi:
        if data["since"] is None:
            parts.append("Friday has not counted anything yet.")
        parts.append(f"Last {d} days: {_plural(mail['received'], 'mail', 'mails')} came in. You read "
                     f"{mail['read']}, moved {mail['trash']} to Trash and archived {mail['archive']}.")
        if category is not None:
            parts.append(f"Most of it was in {category} ({_plural(mail['by_category'][category]['received'], 'mail', 'mails')}).")
        if top:
            parts.append(f"Most of that mail came from {_names(top)}.")
        if meetings["count"]:
            with_ = f", most with {_names(meetings['with'])}" if meetings["with"] else ""
            parts.append(f"You had {_plural(meetings['count'], 'meeting', 'meetings')}{with_}.")
        if data["asked"]:
            parts.append(f"You asked about {_names(data['asked'])} most.")
        if before is not None:
            parts.append(f"Before that, the {d} days earlier: Trash {before['trash']}, archive {before['archive']}, "
                         f"meetings {before['meetings']}.")
        if not data["complete"] and data["since"] is not None:
            parts.append(f"Counting started on {data['since']}, so this is not the full {d} days yet.")
        return " ".join(parts)
    if data["since"] is None:
        parts.append("अभी तक कोई गिनती नहीं हुई है।")
    parts.append(f"पिछले {d} दिन: {mail['received']} मेल आए। आपने {mail['read']} पढ़े, {mail['trash']} ट्रैश में डाले और "
                 f"{mail['archive']} आर्काइव किए।")
    if category is not None:
        parts.append(f"सबसे ज़्यादा मेल {category} में आया ({mail['by_category'][category]['received']})।")
    if top:
        parts.append(f"ज़्यादातर मेल {_names(top)} से आए।")
    if meetings["count"]:
        with_ = f", ज़्यादातर {_names(meetings['with'])} के साथ" if meetings["with"] else ""
        parts.append(f"{meetings['count']} मीटिंग{with_}।")
    if data["asked"]:
        parts.append(f"आपने सबसे ज़्यादा {_names(data['asked'])} के बारे में पूछा।")
    if before is not None:
        parts.append(f"उससे पहले के {d} दिन: ट्रैश {before['trash']}, आर्काइव {before['archive']}, "
                     f"मीटिंग {before['meetings']}।")
    if not data["complete"] and data["since"] is not None:
        parts.append(f"गिनती {data['since']} से शुरू हुई, इसलिए यह पूरे {d} दिन का नहीं है।")
    return " ".join(parts)


LOCKED = ("Private items are locked, so I can't tell you your habits. Say \"unlock private items\" first.",
          "निजी जानकारी बंद है, इसलिए मैं आपकी आदतें नहीं बता सकती। पहले \"प्राइवेट खोलो\" कहिए।")


def spoken(days, now, hindi, gate_open):
    """The reply for a summary request. gate_open is the Windows Hello gate for private items (checked by the caller)."""
    if not gate_open:
        return LOCKED[1 if hindi else 0]
    return text(build(days, now), hindi=hindi)


def due(now):
    if kb_store.read_only():         # a copy: the summaries are the other PC's to keep
        return False
    last = kb_store.meta_get("summaries_run_at")
    return last is None or now - float(last) >= DUE_SECONDS


def recompute(now):
    """Writes the latest summary for each period, and one monthly copy per month (the first in that month).
    Does nothing on a copy (read-only memory)."""
    if kb_store.read_only():
        return
    month = time.strftime("%Y-%m", time.localtime(now))
    for days in PERIODS:
        data = json.dumps(build(days, now), ensure_ascii=False)
        kb_store.summary_put(days, "", now, data)
        if not kb_store.summary_has(days, month):
            kb_store.summary_put(days, month, now, data)
    kb_store.summary_prune(time.strftime("%Y-%m", time.localtime(now - MONTHS_KEPT_DAYS * DAY)))
    kb_store.meta_set("summaries_run_at", repr(now))
