"""Company news, one step at a time: a poll of the feeds for the owner's companies, the evening, morning and weekly
summaries, and the Economic Times lines for the day. Pure code on news_feeds, news_rules, news_store and news_text;
every feed, PDF and model call is passed in, so nothing here touches the network.

Times are IST. Cut-offs: evening 18:30 (the day's items before it), morning 08:00 (the items since the evening before),
weekly Saturday 08:00 (the last seven days). A summary that was missed is given once at the next start.
"""

import logging
import re
from datetime import datetime, time, timedelta, timezone

import news_feeds
import news_rules
import news_store
import news_text

IST = timezone(timedelta(hours=5, minutes=30))
log = logging.getLogger("friday.news")
CUTOFF = {"evening": time(18, 30), "morning": time(8, 0), "weekly": time(8, 0)}
WEEKLY_DAY = 5   # Monday is 0, so Saturday is 5
BARE = 25        # feed text shorter than this, after the company's name, is "bare": the PDF is read
INFORMED = re.compile(r"^.*?has (?:informed|submitted)(?: to)? the exchange(?: about| regarding)?", re.IGNORECASE)
NOISE = re.compile(r"[\"'“”‘’.,:;()\[\]\-–—]")
PREFIX = {"downgrade": "WARNING, rating downgrade. ", "upgrade": "Rating upgrade. ", "reaffirmed": "Rating reaffirmed. "}
OCR_MARK = "(scanned, read by OCR)"   # after a line whose detail or direction came from OCR text
LEAD = {"evening": "Company news for today.", "morning": "Company news since last evening.",
        "weekly": "Company news for the week."}
LEAD_HI = {"evening": "आज की कंपनी खबरें।", "morning": "कल शाम से की कंपनी खबरें।",
           "weekly": "इस हफ़्ते की कंपनी खबरें।"}


def _ist(moment):
    return moment.replace(tzinfo=IST) if moment.tzinfo is None else moment.astimezone(IST)


def _at(text):
    """An ISO time as an IST datetime, or None when it is not one."""
    try:
        return _ist(datetime.fromisoformat(text))
    except (TypeError, ValueError):
        return None


def _hhmm(text, moment):
    """HH:MM of an ISO time, or of the moment when the time is unknown."""
    at = _at(text)
    return (at or _ist(moment)).strftime("%H:%M")


def _cutoff(which, moment):
    """The latest cut-off of this summary at or before the moment (IST)."""
    now = _ist(moment)
    if which == "weekly":
        back = (now.weekday() - WEEKLY_DAY) % 7
        cut = datetime.combine(now.date() - timedelta(days=back), CUTOFF["weekly"], tzinfo=IST)
        return cut if cut <= now else cut - timedelta(days=7)
    cut = datetime.combine(now.date(), CUTOFF[which], tzinfo=IST)
    return cut if cut <= now else cut - timedelta(days=1)


def _window(which, cut):
    """The times a summary covers: the previous evening cut-off up to this one for the evening, yesterday midnight up
    to this morning for the morning, and the seven days before for the weekly. Nothing filed after a cut-off is lost:
    it falls in the next window."""
    if which == "evening":
        return cut - timedelta(days=1), cut
    if which == "morning":
        return datetime.combine(cut.date() - timedelta(days=1), time(0), tzinfo=IST), cut
    return cut - timedelta(days=7), cut


def _bare(item, company):
    """True when the feed text says little beyond the category: after the company's name and "has informed the
    Exchange about", nothing is left, or only the category, or under 25 characters."""
    text = item.text
    if company.name and text.lower().startswith(company.name.lower()):
        text = text[len(company.name):]
    core = NOISE.sub("", INFORMED.sub("", text, count=1)).strip()
    return not core or core.lower() == item.category.lower() or len(core) < BARE


def _line(item, company, moment, model, pdf, summarise):
    """(line, unclear, filing) for one item: its detail, a PDF summary when the text is bare, and the rating prefix.
    An Economic Times item is never bare-checked: it has no PDF. Text read by OCR is marked in the line and its prefix
    is never spoken."""
    bare = item.source != "et" and _bare(item, company)
    rating = item.category.startswith("Credit Rating")
    direction = news_rules.rating_direction(item.text) if rating else ""
    filing = ""
    if (bare or (rating and not direction)) and item.source != "et" and item.link.lower().endswith(".pdf"):
        filing = pdf(item.link)
    scanned = filing.startswith(news_text.OCR_PREFIX)
    body = filing[len(news_text.OCR_PREFIX):] if scanned else filing
    ocr = False
    detail = item.text
    unclear = False
    if bare:
        summary = summarise(body, model) if filing else ""
        if summary:
            detail = summary
            ocr = scanned
        else:
            unclear = True
    prefix = ""
    if rating:
        if not direction and filing:
            direction = news_rules.rating_direction(body)
            ocr = ocr or (scanned and bool(direction))
        if direction:
            prefix = PREFIX[direction]
        else:
            prefix = "Rating direction unavailable. "
            unclear = True
    marker = f" {OCR_MARK}" if ocr else ""
    text = f"{company.name}: {news_rules.label(item)}. {prefix}{detail}{marker} " \
           f"({news_feeds.NAMES[item.source]}, {_hhmm(item.at, moment)})"
    return text, unclear, (filing[:8000] if unclear else "")


def poll(companies, moment, model, state, read=news_feeds.read, pdf=news_text.pdf_text,
         classify=news_text.classify, summarise=news_text.summarise):
    """One poll. Returns the new "now" items for the owner's companies, waiting to be told. Every kept item goes to
    state["items"] for the summaries; a filing seen before is not read again. A feed that can't be read is recorded in
    state["failed"] (and a good read clears it). With no companies, no feed is read at all. The caller saves state."""
    if not companies:
        return []
    now = _ist(moment)
    sources = ["nse", "nse_actions"]
    if any(company.symbol.startswith("BOM:") for company in companies):
        sources.append("bse")
    sources.append("et")
    waiting = []
    for source in sources:
        try:
            items = read(source)
        except news_feeds.FeedError:
            state["failed"][source] = now.isoformat()
            log.info("news: %s couldn't be read", news_feeds.NAMES[source])
            continue
        state["failed"].pop(source, None)
        for item in items:
            company = news_rules.match(item, companies)
            if company is None:
                continue
            key = news_rules.key(item)
            if key in state["seen"]:
                continue
            level = news_rules.level(item)
            if level == "skip":
                continue
            if level == "model":
                level = classify(item.text, model)
                if level == "skip":
                    state["seen"][key] = now.isoformat()   # the model's skip is remembered: no second model call
                    continue
            line, unclear, filing = _line(item, company, now, model, pdf, summarise)
            entry = {"symbol": company.symbol, "name": company.name, "source": item.source,
                     "category": item.category, "level": level, "line": line, "link": item.link,
                     "at": item.at or now.isoformat()}
            news_store.add(state, key, entry, now)
            if level == "now":
                waiting.append({"kind": "news", "symbol": company.symbol, "name": company.name, "line": line,
                                "link": item.link, "level": None, "price": None,
                                "time": _hhmm(item.at, now), "unclear": unclear, "filing": filing})
    news_store.prune(state, now)
    log.info("news: %d new for the owner's companies", len(waiting))
    return waiting


def due(moment, state):
    """The summaries whose cut-off has passed and which are not yet done for that cut-off's date."""
    return [which for which in ("evening", "morning", "weekly")
            if state["done"].get(which, "") != _cutoff(which, moment).date().isoformat()]


def _entries(which, cut, state):
    start, end = _window(which, cut)
    levels = ("now", "evening") if which == "evening" else ("now",)
    picked = []
    for entry in state["items"]:
        at = _at(entry.get("at", ""))
        if entry.get("level") in levels and at is not None and start <= at < end:
            picked.append(entry)
    return picked


def _grouped(entries):
    """The lines, with a company's filings of one category on one day joined, downgrades first, and every link."""
    groups = {}
    for entry in sorted(entries, key=lambda e: (0 if "WARNING, rating downgrade." in e["line"] else 1, e["at"])):
        groups.setdefault((entry["symbol"], entry["category"], entry["at"][:10]), []).append(entry)
    lines, links = [], []
    for group in groups.values():
        first = group[0]
        lines.append(first["line"] if len(group) == 1 else f"{first['line']} ({len(group)} filings)")
        links += [entry["link"] for entry in group if entry["link"]]
    return lines, list(dict.fromkeys(links))


def summary(which, moment, state, hindi):
    """The summary for one cut-off, or None when it has nothing to say. It is marked done for its date either way.
    Returns {"kind": "news_summary", "which", "line", "links", "level", "price", "time"}. A feed that is failing is
    named in it, so "no news" is never said for a feed that could not be read."""
    cut = _cutoff(which, moment)
    lines, links = _grouped(_entries(which, cut, state))
    failed = sorted(state["failed"].items())
    state["done"][which] = cut.date().isoformat()
    if not lines and not failed:
        return None
    parts = [LEAD_HI[which] if hindi else LEAD[which]] + lines
    parts += [f"{news_feeds.NAMES[source]} couldn't be read since {_hhmm(since, moment)}." for source, since in failed]
    return {"kind": "news_summary", "which": which, "line": " ".join(parts), "links": links, "level": None,
            "price": None, "time": _ist(moment).strftime("%H:%M")}


def et_message(moment, state):
    """The Economic Times lines of the evening window, each with its link, one per line. "" when there are none."""
    start, end = _window("evening", _cutoff("evening", moment))
    lines = []
    for entry in state["items"]:
        at = _at(entry.get("at", ""))
        if entry.get("level") == "news" and at is not None and start <= at < end:
            lines.append(f"{entry['line']} {entry['link']}")
    return "\n".join(lines)
