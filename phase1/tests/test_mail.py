"""
Today's mail (mail.py): what counts as a mail request (mail and LinkedIn), how mails are read from the fake Gmail
replies (headers, labels, decoding, limits), and the spoken texts, which hold counts only. No network: google_fakes.py.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_mail.py
"""

import base64
import json
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import mail           # noqa: E402
import google_auth    # noqa: E402
from google_fakes import install, connect, json_reply   # noqa: E402

NOW = datetime(2026, 12, 28, 8, 0)
LIST_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"


# ---------------------------------------------------------------------------
# What counts as a mail request
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "check my mail", "check my email", "any new mail", "any new emails today", "show my emails", "read my mail",
    "what's in my inbox", "do i have any unread mail", "did i get any email today",
    "how many emails do i have", "meri mail dikhao", "koi naya mail hai kya", "मेरे ईमेल दिखाओ",
    "कोई नया मेल आया है क्या", "Please check my mail?",
    "check my gmail", "check my e-mail", "show my emails for today", "do i have any mail for me", "any mail for me",
])
def test_mail_phrases_are_today(text):
    assert mail.request_kind(text) == "today"


def test_yesterday_is_other_day():
    assert mail.request_kind("did i get any mail yesterday") == "other_day"


@pytest.mark.parametrize("text", [
    "show my linkedin mail", "check my linkedin mails", "any linkedin mail", "show linkedin emails",
    "linkedin mail dikhao", "लिंक्डइन के मेल दिखाओ", "do i have any linkedin mail",
])
def test_linkedin_phrases(text):
    assert mail.request_kind(text) == "linkedin"


@pytest.mark.parametrize("text", ["open linkedin", "what is linkedin", "write an email to my boss",
                                  "send a mail to sam", "delete my mail", "archive this email",
                                  "how do i check email in python", "what is gmail", "mail", "email",
                                  "I got a mail from linkedin about a job"])
def test_other_talk_about_mail_is_not_a_mail_request(text):
    assert mail.request_kind(text) is None


# ---------------------------------------------------------------------------
# Reading mails
# ---------------------------------------------------------------------------
def header(name, value):
    return {"name": name, "value": value}


def message(mail_id, sender, subject, labels):
    headers = [header("From", sender)]
    if subject is not None:
        headers.append(header("Subject", subject))
    return {"id": mail_id, "labelIds": labels, "payload": {"headers": headers}}


MAILS = {
    "m1": message("m1", "Sam Sentinel <sam@example.com>", "=?utf-8?q?Lunch_SENTINEL?=", ["UNREAD", "INBOX"]),
    "m2": message("m2", "news@example.com", "Sale SENTINEL-2", ["CATEGORY_PROMOTIONS", "UNREAD"]),
    "m3": message("m3", "LinkedIn <messages-noreply@linkedin.com>", "Someone viewed your profile",
                  ["CATEGORY_SOCIAL", "UNREAD"]),
    "m4": message("m4", "Jobs <jobs@mail.linkedin.com>", None, ["CATEGORY_SOCIAL"]),
    "m5": message("m5", "fake@notlinkedin.com", "Bad\x07 subject \x1b[0m", ["CATEGORY_SOCIAL"]),
}


def fake_gmail(monkeypatch, mails=MAILS, next_token=None):
    fake = install(monkeypatch)
    connect()

    def listing(method, url, headers, body):
        body_json = {"messages": [{"id": key} for key in mails]}
        if next_token:
            body_json["nextPageToken"] = next_token
        return json_reply(body_json)

    fake.route(LIST_URL + "?", listing)
    fake.route(LIST_URL + "/", lambda m, u, h, b: json_reply(mails[u.split("/")[-1].split("?")[0]]))
    return fake


def test_mails_are_read_with_labels_senders_and_subjects(monkeypatch):
    fake = fake_gmail(monkeypatch)
    result = mail.today(NOW)
    assert result["more"] is False
    rows = [(m["id"], m["sender"], m["subject"], m["unread"], m["category"], m["linkedin"]) for m in result["mails"]]
    assert rows == [
        ("m1", "Sam Sentinel", "Lunch SENTINEL", True, "main", False),
        ("m2", "news@example.com", "Sale SENTINEL-2", True, "promotions", False),
        ("m3", "LinkedIn", "Someone viewed your profile", True, "social", True),
        ("m4", "Jobs", "(no subject)", False, "social", True),
        ("m5", "fake@notlinkedin.com", "Bad subject [0m", False, "social", False),
    ]
    listing = fake.gets(LIST_URL + "?")[0]
    query = dict(parse_qsl(urlsplit(listing[1]).query))
    assert query["maxResults"] == "50" and query["q"].startswith("in:inbox after:")
    assert int(query["q"].split("after:")[1]) == int(datetime(2026, 12, 28).timestamp())
    for call in fake.gets(LIST_URL + "/"):
        params = dict(parse_qsl(urlsplit(call[1]).query))
        assert params["format"] == "metadata" and "From" in call[1] and "Subject" in call[1]


def test_long_and_odd_headers_are_capped_and_cleaned(monkeypatch):
    long_name = "N" * 150
    long_subject = "S" * 260
    mails = {"big": message("big", f"{long_name} <big@example.com>", long_subject, ["UNREAD"])}
    fake_gmail(monkeypatch, mails=mails)
    result = mail.today(NOW)
    assert len(result["mails"][0]["sender"]) == 100 and len(result["mails"][0]["subject"]) == 200


def test_a_bad_rfc2047_word_does_not_break_the_read(monkeypatch):
    mails = {"bad": message("bad", "Odd <odd@example.com>", "=?nope?q?=ZZ?=", [])}
    fake_gmail(monkeypatch, mails=mails)
    assert mail.today(NOW)["mails"][0]["sender"] == "Odd"


def test_more_mail_is_reported(monkeypatch):
    fake_gmail(monkeypatch, mails={}, next_token="page-2")
    assert mail.today(NOW) == {"mails": [], "more": True}


def test_the_read_only_rule_holds_for_calendar_and_mail(monkeypatch):
    from calendar_read import CALENDAR_URL
    fake = fake_gmail(monkeypatch)
    fake.route(CALENDAR_URL, lambda m, u, h, b: json_reply({"items": []}))
    import calendar_read
    mail.today(NOW)
    calendar_read.today(NOW)
    for method, url, headers, body in fake.calls:
        host = urlsplit(url).hostname
        if url.startswith(google_auth.TOKEN_URL):
            assert method == "POST"
        elif host in google_auth.API_HOSTS:
            assert method == "GET", url
        else:
            pytest.fail(f"unexpected call {method} {url}")


def test_no_mail_is_said_plainly(monkeypatch):
    fake_gmail(monkeypatch, mails={})
    assert mail.spoken(mail.today(NOW)) == "There is no mail in your inbox today."


def test_mail_counts_are_spoken_and_no_sender_or_subject(monkeypatch):
    mails = {}
    for index in range(12):
        mails[f"x{index}"] = message(f"x{index}", "Person <p@example.com>", f"Subject SENTINEL {index}",
                                     (["UNREAD"] if index < 4 else []) + (["CATEGORY_SOCIAL"] if index < 5 else []))
    fake_gmail(monkeypatch, mails=mails)
    spoken = mail.spoken(mail.today(NOW))
    assert spoken == ("You have 12 mails in your inbox today, 4 unread. 5 of them are promotions or social. "
                      "Senders and subjects are on the screen.")
    assert "SENTINEL" not in spoken and "Person" not in spoken


def test_one_mail_and_linkedin_are_spoken(monkeypatch):
    fake_gmail(monkeypatch, mails={"one": MAILS["m3"]})
    spoken = mail.spoken(mail.today(NOW))
    assert spoken == ("You have 1 mail in your inbox today, 1 unread. 1 of them is promotions or social. "
                      "The sender and subject are on the screen. 1 is from LinkedIn. "
                      "Say show my LinkedIn mail to see them.")
    assert "Someone viewed" not in spoken


def test_linkedin_is_mentioned_with_the_count(monkeypatch):
    fake_gmail(monkeypatch, mails={"a": MAILS["m1"], "b": MAILS["m3"], "c": MAILS["m4"], "d": MAILS["m5"]})
    spoken = mail.spoken(mail.today(NOW))
    assert spoken.endswith("2 are from LinkedIn. Say show my LinkedIn mail to see them.")


def test_the_linkedin_reply(monkeypatch):
    fake_gmail(monkeypatch)
    result = mail.today(NOW)
    linkedin = [m for m in result["mails"] if m["linkedin"]]
    assert mail.linkedin_spoken({"mails": linkedin, "more": False}) == (
        "You have 2 LinkedIn mails today. They are on the screen.")
    assert mail.linkedin_spoken({"mails": linkedin[:1], "more": False}) == (
        "You have 1 LinkedIn mail today. It is on the screen.")
    assert mail.linkedin_spoken({"mails": [], "more": False}) == "There is no LinkedIn mail in your inbox today."
    assert mail.linkedin_spoken({"mails": [], "more": True}) == (
        "There is no LinkedIn mail in your inbox today. I only looked at the newest 50 mails.")
    assert "Sam" not in mail.linkedin_spoken({"mails": linkedin, "more": False})
