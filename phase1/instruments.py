"""The securities list (NSE equity list) and matching a spoken company name to it. Standard library only.

- listed() returns the list from data\\instruments.csv, downloaded again after 30 days. When a download fails, the old
  copy is kept. Without any copy it returns an empty list.
- match() gives at most three candidates: an exact symbol first, then names that share a word with what was said.
  Friday asks which one when there is more than one; it never picks.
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
CACHE = google_auth.DATA / "instruments.csv"   # read at call time; tests point it at a temporary file
MAX_AGE = timedelta(days=30)
MAX_CANDIDATES = 3
TIMEOUT_SECONDS = 10
USER_AGENT = "Mozilla/5.0"
FUZZY_CUTOFF = 0.85
FUZZY_MIN_LENGTH = 5
WORD = re.compile(r"[a-z0-9&]+")


@dataclass(frozen=True)
class Instrument:
    isin: str
    symbol: str   # like NSE:BEL
    name: str


def parse(csv_text):
    """The NSE list. Header names are stripped, because the file's header has spaces after some commas."""
    reader = csv.reader(io.StringIO(csv_text.lstrip("\ufeff")))
    header = None
    found = []
    for row in reader:
        cells = [cell.strip() for cell in row]
        if header is None:
            header = cells
            continue
        if len(cells) != len(header):
            continue
        fields = dict(zip(header, cells))
        symbol = fields.get("SYMBOL", "")
        name = fields.get("NAME OF COMPANY", "")
        if not symbol or not name:
            continue
        found.append(Instrument(fields.get("ISIN NUMBER", ""), f"NSE:{symbol}", name))
    return found


def _words(text):
    return WORD.findall(text.lower())


def _score(tokens, item):
    base = item.symbol.split(":", 1)[1].lower()
    if base in tokens:
        return 100
    name_words = _words(item.name)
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
    tokens = _words(spoken)
    if not tokens:
        return []
    scored = [(_score(tokens, item), index, item) for index, item in enumerate(items)]
    scored = [entry for entry in scored if entry[0] > 0]
    scored.sort(key=lambda entry: (-entry[0], entry[1]))
    return [item for _, _, item in scored[:MAX_CANDIDATES]]


def _download(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as reply:
        return reply.read().decode("utf-8-sig", errors="replace")


def listed(now=None):
    """The securities list. Uses the cached copy unless it is older than 30 days or missing."""
    now = now or datetime.now()
    cached = None
    if CACHE.exists():
        cached = CACHE.read_text(encoding="utf-8", errors="replace")
        age = now - datetime.fromtimestamp(CACHE.stat().st_mtime)
        if age < MAX_AGE and parse(cached):
            return parse(cached)
    try:
        text = _download(LIST_URL)
    except (OSError, ValueError):
        return parse(cached) if cached else []
    found = parse(text)
    if not found:
        return parse(cached) if cached else []
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(text, encoding="utf-8")
    return found
