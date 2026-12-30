"""The securities lists (NSE equities and ETFs) and matching a spoken name to them. Standard library only.

- listed() returns both lists, from data\\instruments.csv and data\\etf_instruments.csv, each downloaded again after 30
  days. When a download fails, that list's old copy is kept, and the other list is not affected. Without a copy it
  contributes nothing.
- match() gives at most three candidates: an exact symbol first (also when spoken with spaces, "liquid bees"), then
  names that share a word with what was said. Friday asks which one when there is more than one; it never picks.
"""

import csv
import difflib
import io
import re
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta

import google_auth

LIST_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
ETF_LIST_URL = "https://nsearchives.nseindia.com/content/equities/eq_etfseclist.csv"
CACHE = google_auth.DATA / "instruments.csv"          # read at call time; tests point it at a temporary file
ETF_CACHE = google_auth.DATA / "etf_instruments.csv"
MAX_AGE = timedelta(days=30)
MAX_CANDIDATES = 3
TIMEOUT_SECONDS = 10
USER_AGENT = "Mozilla/5.0"
FUZZY_CUTOFF = 0.85
FUZZY_MIN_LENGTH = 5
WORD = re.compile(r"[a-z0-9&]+")
STANDALONE_AMPERSAND = re.compile(r"(?<![a-z0-9])&(?![a-z0-9])")
NAME_DROP = frozenset({"limited", "ltd", "india", "indian", "the", "share", "shares", "stock", "bhav", "price", "ka",
                       "ki", "ke"})
NAME_SAME = {"company": "co", "corporation": "corp", "corpn": "corp"}


@dataclass(frozen=True)
class Instrument:
    isin: str
    symbol: str   # like NSE:BEL
    name: str
    etf: bool = False


def parse(csv_text):
    """An NSE list, either header style. Header names are stripped and upper-cased; the ETF list has a SECURITYNAME
    column and the equity list has NAME OF COMPANY."""
    reader = csv.reader(io.StringIO(csv_text.lstrip("\ufeff")))
    header = None
    found = []
    for row in reader:
        cells = [cell.strip() for cell in row]
        if header is None:
            header = [cell.upper() for cell in cells]
            etf = "SECURITYNAME" in header
            continue
        if len(cells) != len(header):
            continue
        fields = dict(zip(header, cells))
        symbol = fields.get("SYMBOL", "")
        name = fields.get("SECURITYNAME" if etf else "NAME OF COMPANY", "")
        isin = fields.get("ISINNUMBER", fields.get("ISIN NUMBER", ""))
        if not symbol or not name:
            continue
        found.append(Instrument(isin, f"NSE:{symbol}", name, etf))
    return found


def _words(text):
    return WORD.findall(text.lower())


def _joined(tokens):
    """Every run of neighbouring words run together, so "liquid bees" can match LIQUIDBEES."""
    return {"".join(tokens[start:end]) for start in range(len(tokens)) for end in range(start + 1, len(tokens) + 1)}


def normal_words(name):
    """A name's words for matching: a standalone & is "and", company is co, corporation and corpn are corp, and words
    such as limited, ltd, india, share and ka are dropped. "M&M" stays one word."""
    text = STANDALONE_AMPERSAND.sub(" and ", str(name or "").lower())
    words = [NAME_SAME.get(word, word) for word in WORD.findall(text)]
    return [word for word in words if word not in NAME_DROP]


def _score(tokens, joined, item):
    base = item.symbol.split(":", 1)[1].lower()
    if base in joined:
        return 100
    name_words = normal_words(item.name)
    score = 0
    for token in tokens:
        if token in name_words:
            score += 1
        elif len(token) >= FUZZY_MIN_LENGTH and difflib.get_close_matches(token, name_words, n=1,
                                                                          cutoff=FUZZY_CUTOFF):
            score += 1
    return score


def match(spoken, items):
    """At most three instruments for a spoken name, best first. An empty list when nothing is close."""
    tokens = normal_words(spoken)
    if not tokens:
        return []
    exact = [item for item in items if normal_words(item.name) == tokens]
    if len(exact) == 1:
        return exact
    joined = _joined(tokens)
    scored = [(_score(tokens, joined, item), index, item) for index, item in enumerate(items)]
    scored = [entry for entry in scored if entry[0] > 0]
    scored.sort(key=lambda entry: (-entry[0], entry[1]))
    return [item for _, _, item in scored[:MAX_CANDIDATES]]


def _download(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as reply:
        return reply.read().decode("utf-8-sig", errors="replace")


def _load(path, url, now):
    """One list: its cached copy while it is under 30 days old, else a download. A failed or empty download keeps the
    old copy."""
    cached = []
    if path.exists():
        cached = parse(path.read_text(encoding="utf-8", errors="replace"))
        age = now - datetime.fromtimestamp(path.stat().st_mtime)
        if cached and age < MAX_AGE:
            return cached
    try:
        text = _download(url)
    except (OSError, ValueError):
        return cached
    found = parse(text)
    if not found:
        return cached
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return found


def listed(now=None):
    """The equity and ETF lists together, each refreshed on its own schedule."""
    now = now or datetime.now()
    return _load(CACHE, LIST_URL, now) + _load(ETF_CACHE, ETF_LIST_URL, now)


def _cached_list(path):
    """One list's disk copy, read as it is (any age). Nothing when there is no copy or it cannot be read."""
    if not path.exists():
        return []
    try:
        return parse(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return []


def cached():
    """The two lists as they were last saved, from disk only: routing uses this, so it never downloads. A list with
    no copy contributes nothing."""
    return _cached_list(CACHE) + _cached_list(ETF_CACHE)
