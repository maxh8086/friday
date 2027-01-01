"""CDSL mail reader (cdsl_import.py, portfolio stage 3, task 2): the table rules, a mail that breaks any rule is
unreadable as a whole, the sender and subject checks, the paging of the search, and a second scan that finds nothing.
Gmail is faked (google_auth.api); the store is a temporary file. Invented names, ISINs and dates only."""

import base64
import datetime
import sys
from pathlib import Path
from urllib.parse import unquote

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import cdsl_import      # noqa: E402
import google_auth      # noqa: E402
import mail             # noqa: E402
import portfolio_store  # noqa: E402

SENDER = "services@cdslindia.co.in"
SUBJECT = "Transactions In Your Demat Account"
QUERY = 'from:services@cdslindia.co.in subject:"Transactions In Your Demat Account" newer_than:1y'
HEADERS = ["Sr. No.", "Company Name", "ISIN", "Quantity", "Debit / Credit", "Date and Time"]
INTERNAL = "1767261600000"                     # an invented arrival time (milliseconds)
INTERNAL_DATE = datetime.datetime.fromtimestamp(1767261600).strftime("%d %b %Y")

SAMPLE = ("<html><body><p>Dear Investor,<p>Intro mentioning your demat account number x99999999x\n"
          "<br></br><br></br>"
          "<table><tr><th>Sr. No.</th><th>Company Name</th><th>ISIN</th><th>Quantity</th><th>Debit / Credit</th>"
          "<th>Date and Time</th></tr><tr><td>1</td><td>EXAMPLE FOODS LIMITED # EQUITY SHARES WITH FACE VALUE RS. "
          "1/- AFTER SUB-DIVISION</td><td>INE999Z01011</td><td>      100.000</td><td>Debit</td>"
          "<td>01/01/2026 10:00:00</td></tr></table>"
          "Disclaimer text.<br></br><p>Regards,<br></br>...<div><img></img></div><div>..<a>link</a></div></body></html>")


# ----- invented mail builders ----------------------------------------------------------------------------------------

def row(name="EXAMPLE FOODS LIMITED # EQUITY SHARES WITH FACE VALUE RS. 1/- AFTER SUB-DIVISION",
        isin="INE999Z01011", debit="Debit", qty="      100.000", date="01/01/2026 10:00:00", sr="1"):
    return [sr, name, isin, qty, debit, date]


def table(rows, headers=HEADERS, close=True):
    head = "<tr>" + "".join(f"<th>{h}</th>" for h in headers) + "</tr>"
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>" for cells in rows)
    return "<table>" + head + body + ("</table>" if close else "")


def markup_with(table_markup):
    return f"<html><body><p>Dear Investor,<p>Intro line.<br></br>{table_markup}Disclaimer text.<p>Regards,</body></html>"


def _b64(text):
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def message(markup, sender=SENDER, subject=SUBJECT, internal=INTERNAL):
    """One mail as Gmail's format=full reply: multipart with one text/html part and no text/plain part."""
    item = {"payload": {"mimeType": "multipart/mixed", "filename": "", "body": {"size": 0},
                        "headers": [{"name": "From", "value": sender}, {"name": "Subject", "value": subject}],
                        "parts": [{"mimeType": "text/html", "filename": "", "headers": [],
                                   "body": {"size": len(markup), "data": _b64(markup)}}]}}
    if internal is not None:
        item["internalDate"] = internal
    return item


def gmail_api(monkeypatch, mails, pages=None):
    """Fakes google_auth.api. mails maps a mail id to its message(); pages is the search result pages (lists of ids),
    all ids in one page by default. Returns the list of (url, params) calls."""
    calls = []
    pages = pages if pages is not None else [list(mails)]

    def api(url, params=None, timeout=None):
        calls.append((url, list(params or [])))
        if url == mail.LIST_URL:
            token = dict(params or []).get("pageToken")
            index = 0 if token is None else int(token[1:])
            reply = {"messages": [{"id": mail_id, "threadId": mail_id} for mail_id in pages[index]]}
            if index + 1 < len(pages):
                reply["nextPageToken"] = f"p{index + 1}"
            return reply
        mail_id = unquote(url[len(mail.LIST_URL) + 1:])
        return mails[mail_id]

    monkeypatch.setattr(google_auth, "api", api)
    return calls


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(portfolio_store, "FILE", tmp_path / "portfolio.bin")
    return tmp_path


# ----- parse: the sample and the table rules --------------------------------------------------------------------------

def test_parses_sample():
    assert cdsl_import.parse("", SAMPLE) == [("INE999Z01011", "EXAMPLE FOODS LIMITED")]


def test_only_markup_is_read():
    assert cdsl_import.parse("INE000000009 Plain Ltd", SAMPLE) == [("INE999Z01011", "EXAMPLE FOODS LIMITED")]
    with pytest.raises(cdsl_import.Unreadable):
        cdsl_import.parse("INE999Z01011 EXAMPLE FOODS LIMITED", "")


def test_long_table_not_cut():
    rows = [row(name=f"EXAMPLE {n} LTD", isin=f"IN{n:010d}", sr=str(n)) for n in range(1, 501)]
    result = cdsl_import.parse("", markup_with(table(rows)))
    assert result == [(f"IN{n:010d}", f"EXAMPLE {n} LTD") for n in range(1, 501)]


UNKNOWN_LAYOUTS = {
    "other header set": markup_with(table([row()], headers=["Sr. No.", "Company", "ISIN", "Quantity",
                                                              "Debit / Credit", "Date and Time"])),
    "missing column": markup_with(table([row()[:3] + row()[4:]], headers=["Sr. No.", "Company Name", "ISIN",
                                                                         "Debit / Credit", "Date and Time"])),
    "no table": "<html><body><p>Dear Investor, nothing to read here.</p></body></html>",
    "extra cell": markup_with(table([row() + ["extra"]])),
    "short row": markup_with(table([row()[:5]])),
    "two tables": markup_with(table([row()]) + table([row(isin="INE000000002")])),
    "unclosed table": markup_with(table([row()], close=False)),
    "no rows": markup_with(table([])),
    "empty markup": "",
}


@pytest.mark.parametrize("markup", list(UNKNOWN_LAYOUTS.values()), ids=list(UNKNOWN_LAYOUTS))
def test_unknown_layout_is_unreadable_whole(markup):
    with pytest.raises(cdsl_import.Unreadable):
        cdsl_import.parse("", markup)


@pytest.mark.parametrize("isin", ["INE00000001", "ine000000001", "INE0000000011", "INE00000000X", "INE-99999999"])
def test_bad_isin_makes_the_mail_unreadable(isin):
    with pytest.raises(cdsl_import.Unreadable):
        cdsl_import.parse("", markup_with(table([row(), row(isin=isin, name="SECOND LTD")])))


@pytest.mark.parametrize("debit", ["Reversal", "debit", "Dr"])
def test_bad_debit_credit_makes_the_mail_unreadable(debit):
    with pytest.raises(cdsl_import.Unreadable):
        cdsl_import.parse("", markup_with(table([row(debit=debit)])))


def test_debit_and_credit_both_count():
    result = cdsl_import.parse("", markup_with(table([row(debit="Debit", isin="INE999Z01011"),
                                                       row(debit="Credit", isin="INE999Z01029", name="THIRD LTD")])))
    assert result == [("INE999Z01011", "EXAMPLE FOODS LIMITED"), ("INE999Z01029", "THIRD LTD")]


def test_same_isin_twice_is_returned_once_with_first_name():
    result = cdsl_import.parse("", markup_with(table([row(name="FIRST LTD"), row(name="SECOND LTD", sr="2")])))
    assert result == [("INE999Z01011", "FIRST LTD")]


def test_header_text_is_whitespace_and_case_insensitive():
    headers = ["  SR.   no. ", "COMPANY name", "isin", "quantity", "Debit  /  Credit", "DATE 10:00 TIME"]
    assert cdsl_import.parse("", markup_with(table([row()], headers=headers))) == [
        ("INE999Z01011", "EXAMPLE FOODS LIMITED")]


def test_unreadable_message_has_no_mail_text():
    with pytest.raises(cdsl_import.Unreadable) as caught:
        cdsl_import.parse("", markup_with(table([row(isin="INE000000099X")])))
    text = str(caught.value)
    assert "EXAMPLE" not in text and "INE" not in text and "x9999" not in text


@pytest.mark.parametrize("raw, expected", [
    ("EXAMPLE FOODS LIMITED # EQUITY", "EXAMPLE FOODS LIMITED"),
    ("  example   foods   limited  # equity", "example foods limited"),
    ("Example Tools Ltd. - Equity", "Example Tools Ltd"),
    ("EXAMPLE TOOLS ltd # x", "EXAMPLE TOOLS ltd"),
    ("EXAMPLE MULTILIMITED # PART", "EXAMPLE MULTILIMITED"),
    ("EXAMPLE SHARES # EQUITY", "EXAMPLE SHARES"),
    ("EXAMPLE SHARES - EQUITY", "EXAMPLE SHARES"),
    ("EXAMPLE SHARES", "EXAMPLE SHARES"),
    ("EXAMPLE -EQUITY", "EXAMPLE -EQUITY"),
])
def test_name_cutting(raw, expected):
    assert cdsl_import.parse("", markup_with(table([row(name=raw)]))) == [("INE999Z01011", expected)]


@pytest.mark.parametrize("raw", ["# EQUITY", "#"])
def test_empty_name_is_unreadable(raw):
    with pytest.raises(cdsl_import.Unreadable):
        cdsl_import.parse("", markup_with(table([row(name=raw)])))


# ----- scan: the search, the sender and subject, the paging ----------------------------------------------------------

def test_wrong_sender_ignored(store, monkeypatch):
    mails = {
        "good": message(SAMPLE),
        "case": message(SAMPLE, sender="CDSL <Services@CDSLindia.co.in>"),
        "other": message(markup_with(table([row(isin="INE000000098")])), sender="alerts@example.com"),
        "lookalike": message(markup_with(table([row(isin="INE000000097")])),
                             sender="services@cdslindia.co.in.example.com"),
        "name only": message(markup_with(table([row(isin="INE000000096")])),
                             sender=f"{SENDER} <bogus@example.com>"),
    }
    gmail_api(monkeypatch, mails)
    found = cdsl_import.scan()
    assert found.mail_ids == ["good", "case"]
    assert found.companies == [("INE999Z01011", "EXAMPLE FOODS LIMITED")]
    assert found.unreadable_dates == []


def test_wrong_subject_ignored(store, monkeypatch):
    mails = {
        "good": message(SAMPLE, subject="  TRANSACTIONS in your   Demat Account, 2026"),
        "reply": message(SAMPLE, subject="Re: Transactions In Your Demat Account"),
        "inside": message(SAMPLE, subject="Your Transactions In Your Demat Account"),
        "longer": message(SAMPLE, subject="Statement for Transactions In Your Demat Account"),
    }
    gmail_api(monkeypatch, mails)
    found = cdsl_import.scan()
    assert found.mail_ids == ["good"]
    assert found.unreadable_dates == []


def test_search_names_sender_subject_and_year(store, monkeypatch):
    calls = gmail_api(monkeypatch, {"good": message(SAMPLE)})
    cdsl_import.scan()
    listing = calls[0][1]
    assert calls[0][0] == mail.LIST_URL
    assert ("q", QUERY) in listing and ("maxResults", "100") in listing


def test_unreadable_mail_is_not_recorded(store, monkeypatch):
    mails = {"good": message(SAMPLE),
             "bad": message(markup_with(table([row(isin="INE00000001")])), internal="1767261600000")}
    gmail_api(monkeypatch, mails)
    found = cdsl_import.scan()
    assert found.mail_ids == ["good"]
    assert found.companies == [("INE999Z01011", "EXAMPLE FOODS LIMITED")]
    assert found.unreadable_dates == [INTERNAL_DATE]


def test_unknown_date_when_arrival_time_is_missing(store, monkeypatch):
    mails = {"bad": message(markup_with(table([])), internal=None)}
    gmail_api(monkeypatch, mails)
    assert cdsl_import.scan().unreadable_dates == ["unknown date"]


def test_no_duplicate_isin_across_mails(store, monkeypatch):
    mails = {"one": message(SAMPLE), "two": message(markup_with(table([row(name="OTHER LTD", sr="9")])))}
    gmail_api(monkeypatch, mails)
    assert cdsl_import.scan().companies == [("INE999Z01011", "EXAMPLE FOODS LIMITED")]


def test_all_result_pages_read(store, monkeypatch):
    mails = {f"m{n}": message(markup_with(table([row(isin=f"IN{n:010d}", name=f"EXAMPLE {n} LTD")])))
             for n in (1, 2, 3)}
    calls = gmail_api(monkeypatch, mails, pages=[["m1"], ["m2"], ["m3"]])
    found = cdsl_import.scan()
    assert found.mail_ids == ["m1", "m2", "m3"]
    assert [name for _isin, name in found.companies] == ["EXAMPLE 1 LTD", "EXAMPLE 2 LTD", "EXAMPLE 3 LTD"]
    listing_calls = [params for url, params in calls if url == mail.LIST_URL]
    assert [dict(params).get("pageToken") for params in listing_calls] == [None, "p1", "p2"]


def test_second_scan_finds_nothing(store, monkeypatch):
    gmail_api(monkeypatch, {"good": message(SAMPLE)})
    first = cdsl_import.scan()
    portfolio_store.add_cdsl(first.mail_ids, first.companies)
    second = cdsl_import.scan()
    assert first.mail_ids == ["good"]
    assert second.mail_ids == [] and second.companies == [] and second.unreadable_dates == []
    assert portfolio_store.cdsl_mails() == {"good"}
