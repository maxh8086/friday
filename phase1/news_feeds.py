"""Company announcement feeds: NSE, NSE corporate actions, BSE and Economic Times. Standard library only.

- Only HTTPS to the allowed hosts, redirects included. Nothing is fetched for any other address.
- A page that is not the feed (HTML, a DOCTYPE, a cut-off file, an error) raises FeedError. It is "couldn't read",
  never "no news".
- Each item keeps only what the rules need: company, scrip, category, text, link and time (ISO, IST; "" if unknown).
"""

import email.utils
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

URLS = {
    "nse": "https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml",
    "nse_actions": "https://nsearchives.nseindia.com/content/RSS/Corporate_action.xml",
    "bse": "https://www.bseindia.com/data/xml/announcements.xml",
    "et": "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms",
}
NAMES = {"nse": "NSE", "nse_actions": "NSE corporate actions", "bse": "BSE", "et": "Economic Times"}
HOSTS = ("nsearchives.nseindia.com", "nsearchives.nseindia.in", "www.nseindia.com", "www.bseindia.com",
         "economictimes.indiatimes.com")
TIMEOUT = 30
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) feed-reader"
IST = timezone(timedelta(hours=5, minutes=30))
SUBJECT = "|SUBJECT:"
EX_DATE = " - Ex-Date"
BSE_CODE = re.compile(r"\s*\(\d+\)\s*$")


class FeedError(Exception):
    """The feed could not be read. Its message is safe to show; it never names a company."""


@dataclass(frozen=True)
class Item:
    source: str
    company: str
    scrip: str
    category: str
    text: str
    link: str
    at: str   # ISO IST, "" unknown


def allowed(url: str) -> bool:
    """True only for an HTTPS address on one of the allowed hosts."""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    return parts.scheme == "https" and (parts.hostname or "") in HOSTS


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to an allowed address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed(newurl):
            raise FeedError("A feed redirected to an address Friday doesn't read.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url: str, limit: int) -> bytes:
    """The body of an allowed HTTPS feed, at most `limit` bytes. FeedError on a bad address, an error, a timeout or
    a body over the limit."""
    if not allowed(url):
        raise FeedError("Friday reads announcements only from the exchanges' and Economic Times' own addresses.")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    opener = urllib.request.build_opener(_CheckedRedirects)
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            if not allowed(response.geturl()):
                raise FeedError("A feed came from an address Friday doesn't read.")
            body = response.read(limit + 1)
    except FeedError:
        raise
    except (OSError, ValueError) as error:
        raise FeedError("A feed couldn't be downloaded.") from error
    if len(body) > limit:
        raise FeedError("A feed is larger than Friday reads.")
    return body


def _text(element, tag: str) -> str:
    found = element.findtext(tag)
    return (found or "").strip()


def _scrip_from_link(link: str) -> str:
    """The part of an exchange PDF's file name before the first underscore, e.g. EXAMPLE_0101...pdf gives EXAMPLE."""
    name = urllib.parse.urlsplit(link).path.rsplit("/", 1)[-1]
    return name.split("_", 1)[0] if "_" in name else ""


def _when(source: str, raw: str) -> str:
    """ISO IST time for a feed's pubDate; "" when the text is not a date this reader knows."""
    if not raw:
        return ""
    if source in ("nse", "nse_actions"):
        try:
            return datetime.strptime(raw, "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST).isoformat()
        except ValueError:
            return ""
    try:
        return email.utils.parsedate_to_datetime(raw).astimezone(IST).isoformat()
    except (TypeError, ValueError, IndexError):
        pass
    try:
        return datetime.strptime(raw, "%d %b %Y %H:%M:%S").replace(tzinfo=IST).isoformat()
    except ValueError:
        return ""


def _item(source: str, element) -> Item:
    title = _text(element, "title")
    description = _text(element, "description")
    link = _text(element, "link")
    at = _when(source, _text(element, "pubDate"))
    if source == "nse":
        text, _, category = description.partition(SUBJECT)
        return Item(source, title, _scrip_from_link(link), category.strip(), text.strip(), link, at)
    if source == "nse_actions":
        company = title.split(EX_DATE, 1)[0].strip()
        return Item(source, company, _scrip_from_link(link), "Corporate action", description, link, at)
    if source == "bse":
        company = BSE_CODE.sub("", title).strip()
        return Item(source, company, _text(element, "scripcode"), "", description, link, at)
    text = f"{title}. {description}" if description else title
    return Item(source, "", "", "", text, link, at)


def parse(source: str, data: bytes) -> list[Item]:
    """The items of one feed. FeedError unless the data is an RSS feed; an empty channel is an empty list."""
    try:
        decoded = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise FeedError("A feed isn't text Friday can read.") from error
    if "<!DOCTYPE" in decoded.upper():
        raise FeedError("A feed with a DOCTYPE is refused.")
    try:
        root = ET.fromstring(decoded.encode("utf-8"))
    except ET.ParseError as error:
        raise FeedError("A feed couldn't be read: it is cut off or is not XML.") from error
    channel = root.find("channel") if root.tag == "rss" else None
    if channel is None:
        raise FeedError("A feed is not an RSS channel.")
    return [_item(source, element) for element in channel.findall("item")]


def read(source: str, fetch=download) -> list[Item]:
    """Downloads and parses one feed. `fetch` is replaced in tests."""
    return parse(source, fetch(URLS[source], 10_000_000))
