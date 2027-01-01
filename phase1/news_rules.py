"""Which of the owner's companies an announcement is about, how it is levelled, and its label. Pure code: no model, no
network. The level decides when Friday tells it:

- "now": told at once (through the price alerts' question)
- "evening", "morning", "weekly": kept for that summary
- "model": a catch-all item the local model classifies (see news_text)
- "news": an Economic Times item, spoken never; read in the evening summary only
- "skip": counted in the log, never kept
"""

import hashlib
import re
from dataclasses import dataclass

WORD = re.compile(r"[a-z0-9&]+")
STANDALONE_AMPERSAND = re.compile(r"(?<![a-z0-9])&(?![a-z0-9])")
NAME_DROP = frozenset({"limited", "ltd", "the"})
NAME_SAME = {"&": "and", "company": "co", "corporation": "corp", "corpn": "corp"}

NOW = {"Outcome of Board Meeting", "Integrated Filing- Financial", "Dividend", "Bonus", "Stock split", "Buyback",
       "Public Announcement - Buyback of Shares", "Post Buyback Public Announcement", "Closure of Buy Back",
       "Rights Issue", "Investor Presentation", "Record Date", "Revised Record date", "Action(s) taken or orders passed",
       "Action(s) initiated or orders passed", "Credit Rating", "Credit Rating- New", "Credit Rating- Revision",
       "Credit Rating- Others", "Bagging/Receiving of orders/contracts", "Awarding of order(s)/contract(s)",
       "Change in Management", "Appointment", "Resignation", "Resignation of Director/KMP/SMP", "Cessation",
       "Change in Director(s)", "Change in Auditors", "Resignation of Statutory Auditor", "Retirement", "Demise",
       "Corporate Insolvency Resolution Process", "Fraud/Default/Arrest", "Defaults on Payment of Interest/Principal",
       "Delisting", "Voluntary Delisting", "Suspension of Trading", "Disruption of Operations",
       "Strikes/Lockouts/Disturbances",
       "Granting/withdrawal/surrender/cancellation/suspension of key licenses/ regulatory approvals"}
SKIP = {"Trading Window", "Copy of Newspaper Publication",
        "Shareholders meeting", "ESOP/ESOS/ESPS", "Declaration of NAV", "Allotment of Securities",
        "Certificate under SEBI (Depositories and Participants) Regulations, 2018",
        "Loss of Share Certificates", "Issue of Duplicate Share Certificate", "Registrar & Share Transfer Agent Update",
        "Address Change", "Trading Plan under PIT", "Structural Digital Database", "Amendment to AOA/MOA",
        "Corrigendum", "Change in Company Secretary/Compliance Officer", "Committee Meeting Updates",
        "Clarification - Financial Results", "Reply to Clarification- Financial results"}
MODEL = {"General Updates", "Updates"}
CONCALL = "Analysts/Institutional Investor Meet/Con. Call Updates"
CONCALL_TEXT = re.compile(r"con(ference)?[ .-]*call|earnings call|transcript|audio|recording", re.IGNORECASE)
BSE_SKIP_TEXT = re.compile(r"\bNAV\b|unit movement|trading window|newspaper", re.IGNORECASE)
UPGRADE = re.compile(r"upgrad", re.IGNORECASE)
DOWNGRADE = re.compile(r"downgrad", re.IGNORECASE)
REAFFIRM = re.compile(r"reaffirm", re.IGNORECASE)
# Words that, right after a company's name in Economic Times text, show a different company ("Example Industries
# Finance Limited" is not "Example Industries Limited").
LONGER_NAME = frozenset({"finance", "financial", "bank", "power", "infra", "infrastructure", "holdings", "housing",
                         "capital", "enterprises", "international", "global", "technologies", "pharma", "motors",
                         "steel", "cements", "energy", "foods", "textiles", "logistics", "insurance", "securities",
                         "hotels", "realty", "estates", "ventures", "software", "systems", "chemicals", "labs",
                         "metals", "fincorp", "leasing", "industries"})


@dataclass(frozen=True)
class Company:
    symbol: str
    name: str


def name_words(name):
    """A company name's words for matching. Only limited, ltd and the are dropped: "India" and "Sample" stay, so
    "Sample India Limited" is not "Sample". A standalone & is "and"; company is co; corporation and corpn are corp."""
    text = STANDALONE_AMPERSAND.sub(" and ", str(name or "").lower())
    words = [NAME_SAME.get(word, word) for word in WORD.findall(text)]
    return [word for word in words if word not in NAME_DROP]


def companies(holdings, watches, follows, known):
    """The owner's companies: the union of holding symbols, watch symbols (an iterable of symbols) and follows, each
    once. A name comes from the holding, then the confirmed company, then the follow. An entry with neither a name
    nor a symbol is left out."""
    rows = [(h.symbol, h.company, 0) for h in holdings]
    rows += [(symbol, "", 3) for symbol in watches]
    rows += [(f.symbol, f.name, 2) for f in follows]
    rows += [(i.symbol, i.name, 1) for i in known]
    found = {}   # key -> [symbol, name, rank of the name]
    for symbol, name, rank in rows:
        if not symbol and not name:
            continue
        key = symbol or "name:" + name
        if key not in found:
            found[key] = [symbol, name, rank]
        elif name and (not found[key][1] or rank < found[key][2]):
            found[key][1:] = [name, rank]
    return [Company(symbol=symbol, name=name) for symbol, name, _ in found.values()]


def _et_mentions(name, text):
    """True when the name's words appear in order in the text, and the next word does not make it a longer name."""
    words = name_words(name)
    if not words or (len(words) == 1 and (len(words[0]) < 4 or words[0] in ("bse", "nse"))):
        return False
    text_words = name_words(text)
    size = len(words)
    for start in range(len(text_words) - size + 1):
        if text_words[start:start + size] == words:
            after = start + size
            if after >= len(text_words) or text_words[after] not in LONGER_NAME:
                return True
    return False


def match(item, companies):
    """The owner's company an item is about, or None. BSE: the BOM symbol only. NSE: the NSE symbol, or the same
    whole name. Economic Times: the name's words in the text."""
    if item.source == "bse":
        code = f"BOM:{item.scrip}" if item.scrip else ""
        return next((c for c in companies if code and c.symbol == code), None)
    if item.source in ("nse", "nse_actions"):
        for company in companies:
            if item.scrip and company.symbol == f"NSE:{item.scrip}":
                return company
        words = name_words(item.company)
        if words:
            for company in companies:
                if name_words(company.name) == words:
                    return company
        return None
    if item.source == "et":
        return next((c for c in companies if _et_mentions(c.name, item.text)), None)
    return None


def level(item):
    """The level of an item (see the module's docstring)."""
    if item.source == "et":
        return "news"
    if item.source == "nse_actions":
        return "now"
    if item.source == "bse":
        return "skip" if BSE_SKIP_TEXT.search(item.text) else "model"
    category = item.category
    if category in NOW:
        return "now"
    if category in SKIP:
        return "skip"
    if category == CONCALL:
        return "now" if CONCALL_TEXT.search(item.text) else "skip"
    if category in MODEL:
        return "model"
    return "evening"


def key(item):
    """A stable id for an item: the same filing seen again gives the same key."""
    parts = (item.source, item.scrip, item.company, item.category, item.text, item.link)
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def rating_direction(text):
    """"upgrade", "downgrade" or "reaffirmed" from a rating text; "" when both or neither word is there."""
    up = bool(UPGRADE.search(text))
    down = bool(DOWNGRADE.search(text))
    if up and down:
        return ""
    if up:
        return "upgrade"
    if down:
        return "downgrade"
    return "reaffirmed" if REAFFIRM.search(text) else ""


def label(item):
    """The short name of what was announced: Earnings, Concall, or the category."""
    if item.category == "Integrated Filing- Financial":
        return "Earnings"
    if item.category == "Outcome of Board Meeting" and "financial results" in item.text.lower():
        return "Earnings"
    if item.category == CONCALL:
        return "Concall"
    if item.category:
        return item.category
    return "News" if item.source == "et" else "Announcement"
