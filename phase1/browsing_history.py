"""
Reads the searches and page titles from Chrome's History file, for the topics Friday learns.

Chrome keeps its History file locked while it runs, so the file is copied first and the copy is read. Only the
search words, page titles, site names and times leave this module. No full address, no page content. Sensitive
visits (banking, health, sex and dating, sign-in) are left out here, before anything else sees them. Logs hold
error type names only.
"""

import ipaddress
import json
import logging
import os
import re
import shutil
import sqlite3
import uuid
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

log = logging.getLogger("friday.browsing")

_LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
USER_DATA = _LOCALAPPDATA / "Google" / "Chrome" / "User Data"
EDGE_USER_DATA = _LOCALAPPDATA / "Microsoft" / "Edge" / "User Data"
TMP = Path(__file__).resolve().parent / "data" / "browsing_tmp"

PROFILE_NAME = re.compile(r"Default|Profile \d+")
EPOCH_OFFSET = 11644473600          # seconds from 1601-01-01 (Chrome's epoch) to 1970-01-01
SKIPPED_TRANSITIONS = (3, 4, 8)     # frames, reloads: not what the user chose to visit
TEXT_LIMIT = 200

# English, Hinglish and Hindi words. This list is best effort: it will miss some pages.
# Word starts only: "embankment" does not match "bank", "Sussex" does not match "sex".
_SENSITIVE_PREFIXES = (
    "bank", "netbanking", "paypal", "salary", "loan", "credit card", "credit score", "credit report", "cibil",
    "mortgage", "insurance", "debt", "mutual fund", "stock price", "stock market", "share price", "demat",
    "cryptocurrenc", "bitcoin", "fixed deposit", "overdraft", "investment", "karz", "karj", "qarz", "udhaar",
    "symptom", "disease", "doctor", "hospital", "clinic", "pharmacy", "pregnan", "cancer", "diabetes", "therapy",
    "depression", "anxiety", "medicine", "abortion", "kidney", "blood pressure", "blood sugar", "blood test",
    "sugar level", "insulin", "chemotherapy", "vaccine", "covid", "infection", "bimari", "bimar", "ilaj", "ilaaj",
    "dawai", "dawaai", "contracept", "porn", "sexual", "condom", "escort", "dating", "viagra", "erectile", "nude",
    "sign[ -]?in", "log[ -]?in", "password")
# Short words: a closing word boundary too, and the plural or obvious form (taxes, sexes). "taxi" does not match.
_SENSITIVE_WHOLE = ("sex", "tax", "otp", "upi", "std", "sti", "emi", "hiv", "dawa")
_SENSITIVE_WORDS = re.compile(
    r"\b(?:" + "|".join(_SENSITIVE_PREFIXES) + r")"
    r"|\b(?:" + "|".join(_SENSITIVE_WHOLE) + r")(?:es|s)?\b",
    re.IGNORECASE)
_SENSITIVE_SIGNIN_SITE = re.compile(r"^(?:login|signin|accounts|auth|sso)\.")
# Site names often run words together (hdfcbank.com, apollohospitals.com), so these match anywhere in the host.
# "embankment" is removed from the host first, so example-embankment.org is not a bank site.
_SENSITIVE_SITE_PARTS = ("bank", "paypal", "hospital", "pharm", "clinic", "onlinesbi", "netmeds")
# Hindi words have vowel signs that break word boundaries, so these are plain substrings.
# "लोन" is not matched inside लोनावला (Lonavala, a place).
_SENSITIVE_HINDI = re.compile(
    "बैंक|डॉक्टर|बीमारी|बीमा|इलाज|दवाई|दवा|लोन(?!ा)|कर्ज़?|उधार|सेक्स|कैंसर|गर्भ|ईएमआई|अस्पताल")


class HistoryError(Exception):
    """The Chrome file could not be read. The message is the error type name only."""


@dataclass(frozen=True)
class Visit:
    kind: str       # "search" or "page"
    text: str       # the search words or the page title
    site: str       # host name without "www."
    at: float       # epoch seconds


def _parse_profile(profile: str) -> tuple[str, str]:
    """Return (browser_key, folder) for 'chrome:<folder>', 'edge:<folder>', or legacy '<folder>'."""
    if not isinstance(profile, str) or not profile:
        raise ValueError("Invalid profile")
    if ":" in profile:
        browser, _, folder = profile.partition(":")
        if browser not in ("chrome", "edge") or not PROFILE_NAME.fullmatch(folder):
            raise ValueError("Invalid profile")
        return browser, folder
    if not PROFILE_NAME.fullmatch(profile):
        raise ValueError("Invalid profile")
    return "chrome", profile


def valid_profile_id(profile: str) -> bool:
    """True when profile is 'Default', 'Profile N', 'chrome:<folder>' or 'edge:<folder>'."""
    try:
        _parse_profile(profile)
        return True
    except ValueError:
        return False


def history_path(profile: str) -> Path:
    """Path to the History SQLite file for 'chrome:<folder>', 'edge:<folder>', or legacy '<folder>'."""
    browser, folder = _parse_profile(profile)
    root = EDGE_USER_DATA if browser == "edge" else USER_DATA
    return root / folder / "History"


def _profile_sort_key(folder: str) -> tuple[int, int, str]:
    if folder == "Default":
        return (0, 0, folder)
    suffix = folder.split(" ", 1)[1] if folder.startswith("Profile ") else ""
    return (1, int(suffix) if suffix.isdigit() else 999999, folder)


def _local_state_names(root: Path) -> dict[str, str]:
    """Friendly profile names from Local State profile.info_cache.<folder>.name, or {} on any error."""
    try:
        data = json.loads((root / "Local State").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    if not isinstance(data, dict):
        return {}
    profile_obj = data.get("profile")
    info_cache = profile_obj.get("info_cache") if isinstance(profile_obj, dict) else None
    if not isinstance(info_cache, dict):
        return {}
    names: dict[str, str] = {}
    for folder, info in info_cache.items():
        if isinstance(folder, str) and isinstance(info, dict):
            raw = info.get("name")
            if isinstance(raw, str) and raw.strip():
                names[folder] = raw.strip()
    return names


def profiles() -> list[str]:
    """The Chrome profile folders under User Data that hold a History file, such as Default and Profile 1."""
    if not USER_DATA.is_dir():
        return []
    return sorted(p.name for p in USER_DATA.iterdir()
                  if PROFILE_NAME.fullmatch(p.name) and (p / "History").is_file())


def all_profiles() -> list[dict[str, str]]:
    """Chrome and Edge profile entries with friendly names from Local State when available."""
    out: list[dict[str, str]] = []
    for browser_id, browser_label, root in (("chrome", "Chrome", USER_DATA), ("edge", "Edge", EDGE_USER_DATA)):
        if not root.is_dir():
            continue
        names = _local_state_names(root)
        folders = sorted(
            (p.name for p in root.iterdir() if PROFILE_NAME.fullmatch(p.name) and (p / "History").is_file()),
            key=_profile_sort_key,
        )
        for folder in folders:
            friendly = names.get(folder) or folder
            label = f"{browser_label} \u2014 {friendly} ({folder})" if friendly != folder else f"{browser_label} \u2014 {folder}"
            out.append({
                "id": f"{browser_id}:{folder}",
                "browser": browser_label,
                "folder": folder,
                "name": friendly,
                "label": label,
            })
    return out


def sensitive(text: str, site: str) -> bool:
    """True when the words or the site are about money, health, sex or dating, or a sign-in page."""
    text = text or ""
    site = (site or "").lower()
    if _SENSITIVE_WORDS.search(text) or _SENSITIVE_WORDS.search(site):
        return True
    if _SENSITIVE_SIGNIN_SITE.match(site):
        return True
    site_name = site.replace("embankment", "")
    if any(part in site_name for part in _SENSITIVE_SITE_PARTS):
        return True
    return _SENSITIVE_HINDI.search(text) is not None


def clear_copies() -> None:
    """Deletes the copy folder. Called at start-up so no stale copy of the file is left behind."""
    shutil.rmtree(TMP, ignore_errors=True)


def read(profile: str, since: float, skip_sites=(), limit: int = 500) -> list[Visit]:
    """The visits in one profile after `since` (epoch seconds), oldest first. Raises HistoryError."""
    try:
        source_history = history_path(profile)
    except ValueError:
        log.warning("Chrome history not read: %s", "ValueError")
        raise HistoryError("ValueError") from None
    copy_dir = TMP / uuid.uuid4().hex
    try:
        source = source_history.parent
        copy_dir.mkdir(parents=True)
        shutil.copy2(source_history, copy_dir / "History")
        if (source / "History-journal").is_file():
            shutil.copy2(source / "History-journal", copy_dir / "History-journal")
        return _read_copy(copy_dir / "History", since, skip_sites, limit)
    except (OSError, sqlite3.Error) as err:
        name = type(err).__name__
        log.warning("Chrome history not read: %s", name)
        raise HistoryError(name) from None
    finally:
        shutil.rmtree(copy_dir, ignore_errors=True)


def _read_copy(path: Path, since: float, skip_sites, limit: int) -> list[Visit]:
    con = sqlite3.connect(path)
    try:
        columns = {row[1] for row in con.execute("PRAGMA table_info(visits)")}
        # Synced visits come from another device: they are not this computer's browsing.
        synced_guard = (" AND (v.originator_cache_guid IS NULL OR v.originator_cache_guid = '')"
                        if "originator_cache_guid" in columns else "")
        sql = ("SELECT v.visit_time, u.url, u.title, k.term FROM visits v "
               "JOIN urls u ON u.id = v.url "
               "LEFT JOIN (SELECT url_id, MIN(term) AS term FROM keyword_search_terms GROUP BY url_id) k "
               "ON k.url_id = u.id "
               "WHERE v.visit_time > ? AND (v.transition & 255) NOT IN (?, ?, ?)" + synced_guard +
               " ORDER BY v.visit_time")
        since_chrome = int((since + EPOCH_OFFSET) * 1_000_000)
        params = (since_chrome, *SKIPPED_TRANSITIONS)
        out: list[Visit] = []
        for when, url, title, term in con.execute(sql, params):
            if len(out) >= limit:
                break
            item = _to_visit(when, url, title, term, skip_sites)
            if item is not None:
                out.append(item)
        return out
    finally:
        con.close()


def _to_visit(when, url, title, term, skip_sites):
    site = _site(url)
    if site is None or _skipped(site, skip_sites):
        return None
    if term and term.strip():
        kind, text = "search", _clean(term)
    else:
        kind, text = "page", _clean(title or "")
    if not text or sensitive(text, site):
        return None
    return Visit(kind, text, site, when / 1_000_000 - EPOCH_OFFSET)


def _site(url: str):
    """The host name of a web address, or None for anything that is not a public web site."""
    try:
        parts = urlsplit(url or "")
    except ValueError:
        return None
    if parts.scheme not in ("http", "https"):
        return None
    host = (parts.hostname or "").lower()
    if not host or host == "localhost" or host.endswith(".localhost"):
        return None
    try:
        ipaddress.ip_address(host)
        return None         # an address such as 192.168.0.1 or [::1] is a device on the home network
    except ValueError:
        pass
    return host[4:] if host.startswith("www.") else host


def _skipped(site: str, skip_sites) -> bool:
    """True when the site is a listed site or one of its sub-domains."""
    return any(site == s or site.endswith("." + s) for s in (x.lower() for x in skip_sites))


def _clean(text: str) -> str:
    """Collapses white space and cuts the text to TEXT_LIMIT characters."""
    return " ".join(text.split())[:TEXT_LIMIT]
