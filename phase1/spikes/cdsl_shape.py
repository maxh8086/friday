"""Shape spike for CDSL's transaction mail (stage 3). The owner runs it once, from phase1:

    .venv\\Scripts\\python.exe spikes\\cdsl_shape.py [data-folder]

It reads up to three recent CDSL transaction mails from Gmail and writes a masked sketch of their layout to
cdsl_shape.txt in the temporary folder. Only the words in KEEP survive; every other letter becomes x and every digit 9.
Punctuation and spaces in STAY survive. Attachments are described by name and type only, never decoded or fetched.
Prints only the path of that file and the number of mails.
"""

import base64
import codecs
import html.parser
import os
import re
import sys
import tempfile
from email.header import decode_header, make_header
from email.utils import parseaddr
from pathlib import Path
from urllib.parse import quote

PHASE1 = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PHASE1))

import google_auth   # noqa: E402
import mail          # noqa: E402
import settings      # noqa: E402

SENDER = "services@cdslindia.co.in"
SUBJECT = "Transactions In Your Demat Account"
QUERY = f'from:{SENDER} subject:"{SUBJECT}" newer_than:1y'
KEEP = {"sr", "no", "company", "name", "isin", "quantity", "qty", "debit", "credit", "date", "time", "account", "bo", "id"}
STAY = set(" \n\t.,:;-/()|&_")
EXTENSIONS = {".pdf", ".htm", ".html", ".txt", ".csv", ".xls", ".xlsx"}
WORD = re.compile(r"\w+")
MIME = re.compile(r"[a-z/.+\-]+")
CHARSET = re.compile(r"charset\s*=\s*[\"']?([\w.\-]+)", re.IGNORECASE)
KNOWN_TAGS = {
    "a", "b", "big", "blockquote", "body", "br", "center", "div", "em", "font", "h1", "h2", "h3", "h4", "h5", "h6",
    "hr", "html", "i", "img", "li", "ol", "p", "pre", "small", "span", "strong", "sub", "sup", "table", "tbody",
    "td", "tfoot", "th", "thead", "tr", "u", "ul",
}
DROPPED = {"script", "style", "head"}


def _mask_chars(text):
    return "".join("9" if ch.isdigit() else ch if ch in STAY else "x" for ch in text)


def mask(text):
    """Keeps the whole words in KEEP and the characters in STAY; every other digit becomes 9, every other character x."""
    out = []
    position = 0
    for match in WORD.finditer(text):
        out.append(_mask_chars(text[position:match.start()]))
        word = match.group()
        out.append(word if word.lower() in KEEP else _mask_chars(word))
        position = match.end()
    out.append(_mask_chars(text[position:]))
    return "".join(out)


class _Skeleton(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.dropping = 0

    def _name(self, tag):
        return tag if tag in KNOWN_TAGS else "tag"

    def handle_starttag(self, tag, attrs):
        if tag in DROPPED:
            self.dropping += 1
        elif not self.dropping:
            self.out.append(f"<{self._name(tag)}>")

    def handle_endtag(self, tag):
        if tag in DROPPED:
            self.dropping = max(0, self.dropping - 1)
        elif not self.dropping:
            self.out.append(f"</{self._name(tag)}>")

    def handle_data(self, data):
        if not self.dropping:
            self.out.append(mask(data))


def skeleton(markup):
    """The tags and masked text of an HTML mail. No attributes, comments, declarations or script, style and head."""
    parser = _Skeleton()
    parser.feed(markup)
    parser.close()
    return "".join(parser.out)


def _decode_body(part):
    data = (part.get("body") or {}).get("data")
    if not isinstance(data, str) or not data:
        return ""
    raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    charset = "utf-8"
    for header in part.get("headers") or []:
        if isinstance(header, dict) and str(header.get("name", "")).lower() == "content-type":
            found = CHARSET.search(str(header.get("value", "")))
            if found:
                charset = found.group(1)
    try:
        codecs.lookup(charset)
    except LookupError:
        charset = "utf-8"
    return raw.decode(charset, errors="replace")


def _parts(part):
    yield part
    for child in part.get("parts") or []:
        if isinstance(child, dict):
            yield from _parts(child)


def _size(part):
    try:
        return int((part.get("body") or {}).get("size") or 0)
    except (TypeError, ValueError):
        return 0


def describe(payload):
    """A line per MIME part: its type, size and, for a file, its masked name and extension when allowed. Plain text is
    masked and HTML is shown as a skeleton. Attachments are never decoded or fetched."""
    lines = []
    for number, part in enumerate(_parts(payload), start=1):
        mime = str(part.get("mimeType") or "")
        mime = mime if MIME.fullmatch(mime) else "other"
        lines.append(f"-- part {number}: {mime}, {_size(part)} bytes")
        filename = part.get("filename")
        if filename:
            stem, ext = os.path.splitext(str(filename))
            kept = ext.lower() if ext.lower() in EXTENSIONS else ""
            lines.append(f"   file: {mask(stem)}{kept}")
            continue
        if mime == "text/plain":
            lines.append(mask(_decode_body(part)))
        elif mime == "text/html":
            lines.append(skeleton(_decode_body(part)))
    return "\n".join(lines) + "\n"


def _header(message, name):
    for header in (message.get("payload") or {}).get("headers") or []:
        if isinstance(header, dict) and str(header.get("name", "")).lower() == name.lower():
            return str(header.get("value") or "")
    return ""


def _is_cdsl(message):
    sender = parseaddr(_header(message, "From"))[1]
    subject = str(make_header(decode_header(_header(message, "Subject"))))
    return sender == SENDER and SUBJECT.lower() in subject.lower()


def _point_at(folder):
    data = Path(folder)
    google_auth.DATA = data
    google_auth.CLIENT_JSON = data / "google_client.json"
    google_auth.CLIENT_FILE = data / "google_client.bin"
    google_auth.TOKEN_FILE = data / "google_token.bin"
    settings.PREFERENCES_FILE = data / "preferences.json"


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args:
        _point_at(args[0])
    try:
        listing = google_auth.api(mail.LIST_URL, [("q", QUERY), ("maxResults", "3")])
        payloads = []
        for hit in listing.get("messages") or []:
            message = google_auth.api(f"{mail.LIST_URL}/{quote(str(hit['id']), safe='')}", [("format", "full")])
            if _is_cdsl(message):
                payloads.append(message["payload"])
    except google_auth.GoogleError as error:
        print(error)
        return 1
    except Exception as error:   # only the type name: the text may hold mail content
        print(type(error).__name__)
        return 1
    if not payloads:
        print("No CDSL transaction mail found in the last year. Nothing was written.")
        return 0
    text = "".join(f"== mail {number} ==\n{describe(payload)}" for number, payload in enumerate(payloads, start=1))
    target = Path(tempfile.gettempdir()) / "cdsl_shape.txt"
    target.write_text(text, encoding="utf-8")
    print(f"Wrote {target} for {len(payloads)} mail(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
