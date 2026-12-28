"""
The speech normaliser: turns written text into words that Kokoro says correctly.

speakable(text) runs the rules in a fixed order and never paraphrases: markdown, file names and flags,
versions and Latin abbreviations, big O, money, units, dates, then the pronunciations file
(pronunciations.json, reloaded when its modification time changes). split_sentences() is the one sentence
splitter used for speech. Pure Python; the only dependency is num2words.
"""

import datetime
import json
import logging
import re
from pathlib import Path

from num2words import num2words

HERE = Path(__file__).parent
PRONUNCIATIONS_FILE = HERE / "pronunciations.json"
log = logging.getLogger("friday")


# ---------------------------------------------------------------------------
# 1. Markdown
# ---------------------------------------------------------------------------
FENCE = re.compile(r"```.*?```", re.DOTALL)
HEADING = re.compile(r"(?m)^[ \t]{0,3}#{1,6}[ \t]+")
BULLET = re.compile(r"(?m)^[ \t]*[-*+][ \t]+")
EMPHASIS_STAR = re.compile(r"\*+(?=\S)([^*\n]+?)(?<=\S)\*+")
EMPHASIS_UNDER = re.compile(r"(?<!\w)_+(?=\S)([^_\n]+?)(?<=\S)_+(?!\w)")
# A star between numbers, or between a word and a number or word, is multiplication, not emphasis.
MULTIPLY = re.compile(r"(?<=\d)[ \t]*\*[ \t]*(?=[\w(])|(?<=\w)[ \t]\*[ \t](?=\w)|(?<=[\w)])[ \t]*\*[ \t]*(?=\d)")


def _multiplication(text):
    text = BIG_O.sub(lambda match: "O(" + match.group(1).replace("*", " times ") + ")", text)
    return MULTIPLY.sub(" times ", text)


def _markdown(text):
    text = FENCE.sub(" The code is on screen. ", text)
    text = _multiplication(text)
    text = HEADING.sub("", text)
    text = BULLET.sub("", text)
    text = text.replace("`", "")
    text = EMPHASIS_STAR.sub(r"\1", text)
    text = EMPHASIS_UNDER.sub(r"\1", text)
    text = text.replace("*", "")
    return re.sub(r"_+", " ", text)          # underscores inside identifiers become a space


# ---------------------------------------------------------------------------
# 2. File names, dotted names and flags
# ---------------------------------------------------------------------------
FILE_NAME = re.compile(r"(?<![\w.\-])([A-Za-z0-9_\-]+(?:\.[A-Za-z0-9_\-]+)*)\.(md|py|json|js|ts|sh|yaml|yml|csv|txt|exe)(?!\w)",
                       re.IGNORECASE)
EXTENSION_WORDS = {
    "md": "M D", "py": "pie", "json": "jason", "js": "J S", "ts": "T S", "sh": "S H",
    "yaml": "yamel", "yml": "yamel", "csv": "C S V", "txt": "text", "exe": "E X E",
}
FLAG = re.compile(r"(?<![\w-])--([A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*)")


def _file_name(match):
    name, extension = match.group(1), match.group(2).lower()
    spoken_name = "read me" if name.lower() == "readme" else name.replace(".", " dot ")
    return f"{spoken_name} dot {EXTENSION_WORDS[extension]}"


def _flag(match):
    return "dash dash " + match.group(1).replace("-", " ")


def _file_names(text):
    text = FILE_NAME.sub(_file_name, text)
    return FLAG.sub(_flag, text)


# ---------------------------------------------------------------------------
# 3. Versions and Latin abbreviations
# ---------------------------------------------------------------------------
VERSION = re.compile(r"(?<![\w.])(?:[Vv]ersion\s+)?v(\d+(?:\.\d+)+)(?!\w)")


def _version(match):
    return "version " + match.group(1).replace(".", " point ")


def _versions_and_abbreviations(text):
    text = VERSION.sub(_version, text)
    text = re.sub(r"(?<!\w)e\.g\.", "for example", text, flags=re.IGNORECASE)
    text = re.sub(r"(?<!\w)i\.e\.", "that is", text, flags=re.IGNORECASE)
    text = re.sub(r"(?<!\w)etc\.(?=\s+[a-z]|\s*[,;:)])", "and so on", text)     # mid-sentence: no full stop
    text = re.sub(r"(?<!\w)etc\.", "and so on.", text)                          # sentence end keeps its stop
    return re.sub(r"(?<!\w)Dr\.", "Doctor", text)


# ---------------------------------------------------------------------------
# 4. Big O
# ---------------------------------------------------------------------------
BIG_O = re.compile(r"(?<!\w)O\(([^()\n]{1,20})\)")


def _big_o(match):
    body = match.group(1).replace("^2", " squared").replace("^3", " cubed")
    return f"big O of {body}"


# ---------------------------------------------------------------------------
# 5. Money, units and dates
# ---------------------------------------------------------------------------
# Western (1,000,000) and Indian (1,00,000) digit grouping, or no grouping.
INTEGER = r"\d{1,3}(?:,\d{2,3})*,\d{3}|\d+"
MONEY = re.compile("([$\u20b9\u20ac\u00a3])(" + INTEGER + r")(?:\.(\d+))?"
                   r"(?:\s?(thousand|million|billion|trillion|lakh|crore)\b|(bn|[kKMB])(?![A-Za-z]))?(?!\d)")
MONEY_NAMES = {
    "$": ("dollar", "dollars", "cent", "cents"),
    "\u20b9": ("rupee", "rupees", "paisa", "paise"),
    "\u20ac": ("euro", "euros", "cent", "cents"),
    "\u00a3": ("pound", "pounds", "penny", "pence"),
}
MAGNITUDE_SHORT = {"k": "thousand", "K": "thousand", "M": "million", "B": "billion", "bn": "billion"}


def _money(match):
    one, many, small_one, small_many = MONEY_NAMES[match.group(1)]
    whole = int(match.group(2).replace(",", ""))
    magnitude = match.group(4) or MAGNITUDE_SHORT.get(match.group(5) or "")
    if magnitude:
        number = num2words(whole)
        if match.group(3):
            number += " point " + " ".join(num2words(int(digit)) for digit in match.group(3))
        return f"{number} {magnitude} {many}"
    cents = int((match.group(3) or "0")[:2].ljust(2, "0"))
    parts = []
    if whole or cents == 0:
        parts.append(f"{num2words(whole)} {one if whole == 1 else many}")
    if cents:
        parts.append(f"{num2words(cents)} {small_one if cents == 1 else small_many}")
    return " and ".join(parts)


NUMBER = r"\d{1,3}(?:,\d{2,3})*,\d{3}(?:\.\d+)?|\d+(?:\.\d+)?"
UNIT_WORDS = r"(?:km|kg|GB|MB|ms|\u00b0C|%|m|g|s)"
UNIT = re.compile(r"(?<![\w.])(" + NUMBER + r")\s?(km|kg|GB|MB|ms|\u00b0C|%|m|g|s)(?![A-Za-z])")
RANGE = re.compile(r"(\d)-(?=\d[\d,.]*\s?" + UNIT_WORDS + r"(?![A-Za-z]))")       # 5-10s -> 5 to 10s
SIGN = re.compile(r"(?<![\w.])-(?=\d[\d,.]*\s?" + UNIT_WORDS + r"(?![A-Za-z]))")   # -5 C -> minus 5 C
UNIT_NAMES = {
    "km": ("kilometer", "kilometers"),
    "kg": ("kilogram", "kilograms"),
    "GB": ("gigabyte", "gigabytes"),
    "MB": ("megabyte", "megabytes"),
    "ms": ("millisecond", "milliseconds"),
    "\u00b0C": ("degree Celsius", "degrees Celsius"),
    "m": ("meter", "meters"),
    "g": ("gram", "grams"),
    "s": ("second", "seconds"),
}


def _is_decade_or_plural(match):
    """True when the attached s is not seconds: 1990s, '80s, the 100s, or 100s of files."""
    number = match.group(1)
    before = match.string[:match.start()]
    after = match.string[match.end():]
    if re.fullmatch(r"(?:19|20)\d0", number):
        return True
    if before.endswith("'"):
        return True
    if number.endswith("0") and re.search(r"\bthe\s+$", before):
        return True
    return after.startswith(" of")


def _unit(match):
    if match.group(2) == "s" and _is_decade_or_plural(match):
        return match.group(0)
    number, unit = match.group(1).replace(",", ""), match.group(2)
    value = float(number) if "." in number else int(number)
    words = num2words(value)
    if unit == "%":
        return f"{words} percent"
    one, many = UNIT_NAMES[unit]
    return f"{words} {one if value == 1 else many}"


DATE = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})/(\d{4})(?![\d/])")
MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]


def _date(match):
    try:
        day = datetime.date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
    except ValueError:
        return match.group(0)
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def _money_units_dates(text):
    text = MONEY.sub(_money, text)
    text = RANGE.sub(r"\1 to ", text)
    text = SIGN.sub("minus ", text)
    text = UNIT.sub(_unit, text)
    return DATE.sub(_date, text)


# ---------------------------------------------------------------------------
# 6. Pronunciations (pronunciations.json, next to this file)
# ---------------------------------------------------------------------------
_loaded = {"key": None, "pairs": []}


def _pairs_from(data):
    if not isinstance(data, dict):
        raise ValueError("the file must hold a JSON object")
    pairs = []
    for key, value in sorted(data.items(), key=lambda item: len(item[0]), reverse=True):
        if not isinstance(key, str) or not isinstance(value, str) or not key:
            continue
        pattern = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(key) + r"(?![A-Za-z0-9_])",
                             re.IGNORECASE if key == key.lower() else 0)
        pairs.append((pattern, value))
    return pairs


def _load_pronunciations(path):
    """Returns the (pattern, spoken) pairs for the file. Reloads only when its modification time changes;
    a missing or broken file gives no pairs and one warning for that version of the file."""
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        stamp = None
    key = (str(path), stamp)
    if _loaded["key"] == key:
        return _loaded["pairs"]
    pairs = []
    if stamp is None:
        log.warning("pronunciations.json is missing; no pronunciations are applied")
    else:
        try:
            pairs = _pairs_from(json.loads(path.read_text(encoding="utf-8")))
        except Exception as error:
            log.warning("pronunciations.json cannot be read; no pronunciations are applied: %s", error)
    _loaded.update(key=key, pairs=pairs)
    return pairs


def _pronounce(text):
    for pattern, spoken in _load_pronunciations(Path(PRONUNCIATIONS_FILE)):
        text = pattern.sub(lambda match, spoken=spoken: spoken, text)
    return text


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def speakable(text):
    """The text as Kokoro should say it. Rules run in a fixed order; words are never paraphrased."""
    text = _markdown(text)
    text = _file_names(text)
    text = _versions_and_abbreviations(text)
    text = BIG_O.sub(_big_o, text)
    text = _money_units_dates(text)
    text = _pronounce(text)
    return re.sub(r"\s+", " ", text).strip()


# Abbreviations that must not end a sentence. "etc." is protected only before a lower-case word,
# so "Then we left." after "etc." still splits. Case is exact: "ms." (milliseconds) is not "Ms."
ABBREVIATION = re.compile(r"\b(?:[Ee]\.g|[Ii]\.e|Dr|Mr|Mrs|Ms|vs)\.|\betc\.(?=\s+[a-z])")


def split_sentences(text):
    """Splits speech into sentences. Never splits after e.g. i.e. etc. Dr. Mr. Mrs. Ms. vs."""
    protected = ABBREVIATION.sub(lambda match: match.group(0)[:-1] + "\x00", text)
    parts = re.split(r"(?<=[.!?\u0964\u0965])\s+", protected)
    return [part.replace("\x00", ".").strip() for part in parts if part.strip()]
