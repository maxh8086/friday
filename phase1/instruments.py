"""The confirmed companies: the Instrument type, and matching a spoken name to them. Standard library only.

- match() gives at most three candidates: an exact symbol first (also when spoken with spaces, "liquid bees"), then
  names that share a word with what was said. Friday asks which one when there is more than one; it never picks.
- Companies that are not confirmed yet are not matched here: their symbol is looked up through the quote sheet
  (portfolio_chat._resolve), so no securities list is downloaded or kept.
"""

import difflib
import re
from dataclasses import dataclass

MAX_CANDIDATES = 3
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
    symbol: str   # like NSE:BEL, or BOM:500049 for a BSE company
    name: str
    etf: bool = False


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
