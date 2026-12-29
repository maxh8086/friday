"""
Hindi replies (v0.2.52): mail, LinkedIn mail, calendar, the daily summary and the reminder list answer in Hindi when the
request is Hindi (hindi_replies.wants). English replies are unchanged. Made-up data only.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_hindi_replies.py
"""

import asyncio
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import calendar_read   # noqa: E402
import daily           # noqa: E402
import hindi          # noqa: E402
import hindi_replies   # noqa: E402
import intent          # noqa: E402
import mail            # noqa: E402
import mail_actions    # noqa: E402
import reminders       # noqa: E402
import server          # noqa: E402
import settings        # noqa: E402
from test_google_server import (   # noqa: E402
    SENTINEL, ask, friday_lines, inbox, events, no_model,
)
from test_listening import env, run, TIMEOUT   # noqa: F401,E402

NOW = datetime(2026, 12, 28, 12, 0)
NOON = NOW.timestamp()


def mail_row(unread=False, category="main", linkedin=False, sender=f"Sam {SENTINEL}", subject=f"Lunch {SENTINEL}"):
    return {"sender": sender, "subject": subject, "unread": unread, "category": category, "linkedin": linkedin}


def event(start=None, when=None, title=f"Review {SENTINEL}"):
    if start is not None:
        return {"when": start, "start": start, "title": title, "location": ""}
    return {"when": when, "start": "", "title": title, "location": ""}


ALL_DAY = {"when": "All day", "start": "", "title": f"Offsite {SENTINEL}", "location": ""}
RUNNING = {"when": "Until 5:00 pm", "start": "", "title": f"Long call {SENTINEL}", "location": ""}


# ---------------------------------------------------------------------------
# Which requests are Hindi
# ---------------------------------------------------------------------------
def test_devanagari_is_hindi():
    assert hindi_replies.wants("कोई नया email आया है क्या") is True


def test_two_romanised_hindi_words_are_hindi():
    assert hindi_replies.wants("koi naya mail aaya kya") is True


def test_in_english_wins_over_hindi_words():
    assert hindi_replies.wants("koi naya mail aaya kya in english") is False


def test_english_phrases_are_not_hindi():
    assert hindi_replies.wants("check my mail") is False
    assert hindi_replies.wants("any new mail") is False
    assert hindi_replies.wants("in english") is False


# ---------------------------------------------------------------------------
# Mail
# ---------------------------------------------------------------------------
def test_mail_empty_in_hindi():
    assert mail.spoken({"mails": [], "more": False}, hindi=True) == "आज आपके इनबॉक्स में कोई मेल नहीं है।"


def test_mail_one_unread_in_hindi():
    text = mail.spoken({"mails": [mail_row(unread=True)], "more": False}, hindi=True)
    assert text == "आज आपके इनबॉक्स में 1 मेल है, 1 बिना पढ़े। भेजने वाला और विषय स्क्रीन पर हैं।"


def test_mail_one_read_in_hindi():
    text = mail.spoken({"mails": [mail_row()], "more": False}, hindi=True)
    assert text == "आज आपके इनबॉक्स में 1 मेल है, कोई भी बिना पढ़ा नहीं। भेजने वाला और विषय स्क्रीन पर हैं।"


def test_mail_many_in_hindi():
    mails = [mail_row(unread=True), mail_row(unread=True), mail_row()]
    text = mail.spoken({"mails": mails, "more": False}, hindi=True)
    assert text == "आज आपके इनबॉक्स में 3 मेल हैं, 2 बिना पढ़े। भेजने वाले और विषय स्क्रीन पर हैं।"


def test_mail_more_than_fifty_in_hindi():
    mails = [mail_row(unread=True), mail_row()]
    text = mail.spoken({"mails": mails, "more": True}, hindi=True)
    assert text == "आज आपके इनबॉक्स में 50 से ज़्यादा मेल हैं, 1 बिना पढ़े। भेजने वाले और विषय स्क्रीन पर हैं।"


def test_mail_social_count_in_hindi_one_and_many():
    one = [mail_row(unread=True), mail_row(category="promotions")]
    assert mail.spoken({"mails": one, "more": False}, hindi=True) == (
        "आज आपके इनबॉक्स में 2 मेल हैं, 1 बिना पढ़े। इनमें से 1 प्रमोशन या सोशल है। भेजने वाले और विषय स्क्रीन पर हैं।")
    many = [mail_row(unread=True), mail_row(category="promotions"), mail_row(category="social")]
    assert mail.spoken({"mails": many, "more": False}, hindi=True) == (
        "आज आपके इनबॉक्स में 3 मेल हैं, 1 बिना पढ़े। इनमें से 2 प्रमोशन या सोशल हैं। भेजने वाले और विषय स्क्रीन पर हैं।")


def test_mail_linkedin_sentence_in_hindi():
    text = mail.spoken({"mails": [mail_row(linkedin=True)], "more": False}, hindi=True)
    assert text == ("आज आपके इनबॉक्स में 1 मेल है, कोई भी बिना पढ़ा नहीं। भेजने वाला और विषय स्क्रीन पर हैं। "
                    "1 LinkedIn से है। देखने के लिए कहिए: show my LinkedIn mail.")


def test_mail_hindi_never_says_a_sender_or_subject():
    text = mail.spoken({"mails": [mail_row(unread=True, linkedin=True), mail_row(category="social")], "more": False},
                       hindi=True)
    assert SENTINEL not in text and "Sam" not in text and "Lunch" not in text


def test_mail_english_unchanged():
    text = mail.spoken({"mails": [mail_row(unread=True)], "more": False})
    assert text == "You have 1 mail in your inbox today, 1 unread. The sender and subject are on the screen."


def test_linkedin_none_one_many_and_more_in_hindi():
    assert mail.linkedin_spoken({"mails": [], "more": False}, hindi=True) == \
        "आपके इनबॉक्स में कोई LinkedIn मेल नहीं है।"
    assert mail.linkedin_spoken({"mails": [mail_row(linkedin=True)], "more": False}, hindi=True) == \
        "आपके इनबॉक्स में 1 LinkedIn मेल है। वह स्क्रीन पर है।"
    three = [mail_row(linkedin=True)] * 3
    assert mail.linkedin_spoken({"mails": three, "more": False}, hindi=True) == \
        "आपके इनबॉक्स में 3 LinkedIn मेल हैं। वे स्क्रीन पर हैं।"
    assert mail.linkedin_spoken({"mails": [mail_row(linkedin=True)], "more": True}, hindi=True) == \
        "आपके इनबॉक्स में 1 LinkedIn मेल है। वह स्क्रीन पर है। मैंने सिर्फ़ सबसे नए 50 मेल देखे हैं।"


def test_linkedin_english_unchanged():
    assert mail.linkedin_spoken({"mails": [], "more": False}) == "There is no LinkedIn mail in your inbox."


# ---------------------------------------------------------------------------
# Calendar
# ---------------------------------------------------------------------------
def test_calendar_empty_in_hindi():
    assert calendar_read.spoken({"events": [], "more": False}, hindi=True) == "आज आपके कैलेंडर में कुछ नहीं है।"


def test_calendar_one_timed_event_in_hindi():
    text = calendar_read.spoken({"events": [event("9:00 am")], "more": False}, hindi=True)
    assert text == "आज आपके 1 इवेंट है, 9:00 am बजे। उसका नाम स्क्रीन पर है।"


def test_calendar_timed_and_all_day_in_hindi():
    events_ = [event("9:00 am"), event("11:00 am"), ALL_DAY]
    text = calendar_read.spoken({"events": events_, "more": False}, hindi=True)
    assert text == "आज आपके 3 इवेंट हैं, 9:00 am और 11:00 am बजे, और 1 पूरे दिन के। उनके नाम स्क्रीन पर हैं।"


def test_calendar_only_all_day_in_hindi():
    text = calendar_read.spoken({"events": [ALL_DAY], "more": False}, hindi=True)
    assert text == "आज आपके 1 इवेंट है, पूरे दिन का। उसका नाम स्क्रीन पर है।"


def test_calendar_only_running_in_hindi():
    text = calendar_read.spoken({"events": [RUNNING], "more": False}, hindi=True)
    assert text == "आज आपके 1 इवेंट है, 1 अभी चल रहे। उसका नाम स्क्रीन पर है।"


def test_calendar_more_than_fifty_in_hindi():
    text = calendar_read.spoken({"events": [event("9:00 am")], "more": True}, hindi=True)
    assert text == "आज आपके 50 से ज़्यादा इवेंट हैं। उनके नाम स्क्रीन पर हैं।"


def test_calendar_hindi_never_says_a_title():
    text = calendar_read.spoken({"events": [event("9:00 am"), ALL_DAY], "more": False}, hindi=True)
    assert SENTINEL not in text


def test_calendar_english_unchanged():
    text = calendar_read.spoken({"events": [event("9:00 am")], "more": False})
    assert text == "You have 1 event today, at 9:00 am. Its name is on the screen."


# ---------------------------------------------------------------------------
# Daily summary (spoken line only)
# ---------------------------------------------------------------------------
def fake_day(monkeypatch, events_=(), more_events=False, mails=(), more_mails=False, actions=()):
    monkeypatch.setattr(calendar_read, "today", lambda now=None: {"events": list(events_), "more": more_events})
    monkeypatch.setattr(mail, "today", lambda now=None: {"mails": list(mails), "more": more_mails})
    monkeypatch.setattr(mail_actions, "ours", lambda since: list(actions))


def test_daily_summary_in_hindi_with_actions(monkeypatch):
    fake_day(monkeypatch, events_=[event("9:00 am"), event("11:00 am")],
             mails=[mail_row(unread=True), mail_row(), mail_row()],
             actions=[("a", "trash", 0), ("b", "archive", 0), ("c", "archive", 0)])
    spoken, _ = daily.build(NOW, hindi=True)
    assert spoken == ("आज आपके 2 इवेंट हैं और इनबॉक्स में 3 मेल हैं, 1 बिना पढ़े। "
                      "Friday से आपने 1 Trash में डाले और 2 archive किए। बाकी जानकारी स्क्रीन पर है।")


def test_daily_summary_in_hindi_nothing_today(monkeypatch):
    fake_day(monkeypatch)
    spoken, _ = daily.build(NOW, hindi=True)
    assert spoken == "आज आपके कोई इवेंट नहीं है और इनबॉक्स में कोई मेल नहीं है। बाकी जानकारी स्क्रीन पर है।"


def test_daily_summary_in_hindi_more_than_fifty(monkeypatch):
    fake_day(monkeypatch, more_events=True, more_mails=True)
    spoken, _ = daily.build(NOW, hindi=True)
    assert spoken == ("आज आपके 50 से ज़्यादा इवेंट हैं और इनबॉक्स में 50 से ज़्यादा मेल हैं। "
                      "बाकी जानकारी स्क्रीन पर है।")


def test_daily_summary_hindi_never_says_a_title(monkeypatch):
    fake_day(monkeypatch, events_=[event("9:00 am")], mails=[mail_row(unread=True)])
    spoken, view = daily.build(NOW, hindi=True)
    assert SENTINEL not in spoken and view["rows"]        # the screen still has the rows


def test_daily_summary_english_unchanged(monkeypatch):
    fake_day(monkeypatch)
    spoken, _ = daily.build(NOW)
    assert spoken == ("Today you have no events and no mail in your inbox. Details are on the screen.")


# ---------------------------------------------------------------------------
# Reminders list
# ---------------------------------------------------------------------------
def test_reminders_none_in_hindi():
    assert reminders.listing(NOON, hindi=True) == "आपका कोई reminder या timer नहीं है।"


def test_reminders_list_in_hindi_today_and_tomorrow(monkeypatch):
    monkeypatch.setattr(reminders, "_load", lambda: [
        {"id": "1", "text": "buy milk", "due": datetime(2026, 12, 28, 17, 0).timestamp()},
        {"id": "2", "text": "call mom", "due": datetime(2026, 12, 29, 9, 0).timestamp()},
    ])
    assert reminders.listing(NOON, hindi=True) == \
        "आपके 2 reminder या timer हैं: buy milk, आज 5:00 pm बजे; call mom, कल 9:00 am बजे।"


def test_reminders_list_in_hindi_other_day_has_no_on(monkeypatch):
    monkeypatch.setattr(reminders, "_load", lambda: [
        {"id": "1", "text": "pay rent", "due": datetime(2026, 12, 31, 10, 0).timestamp()},
    ])
    assert reminders.listing(NOON, hindi=True) == "आपका 1 reminder या timer है: pay rent, Thu 31 Dec 10:00 am बजे।"


def test_reminders_list_english_unchanged(monkeypatch):
    monkeypatch.setattr(reminders, "_load", lambda: [
        {"id": "1", "text": "buy milk", "due": datetime(2026, 12, 28, 17, 0).timestamp()},
    ])
    assert reminders.listing(NOON) == "You have 1: buy milk at 5:00 pm today."


def test_fixed_list_command_answers_in_hindi_when_asked_in_hindi(monkeypatch):
    monkeypatch.setattr(reminders, "_load", lambda: [])
    assert reminders.handle("list my reminders", now=NOON, hindi=True) == "आपका कोई reminder या timer नहीं है।"
    assert reminders.handle("list my reminders", now=NOON) == "You have no reminders or timers."


# ---------------------------------------------------------------------------
# The server: a Hindi request gets a Hindi reply, an English one an English reply
# ---------------------------------------------------------------------------
HINDI_MAIL = ("आज आपके इनबॉक्स में 2 मेल हैं, 1 बिना पढ़े। इनमें से 1 प्रमोशन या सोशल है। "
              "भेजने वाले और विषय स्क्रीन पर हैं। 1 LinkedIn से है। देखने के लिए कहिए: show my LinkedIn mail.")


# The transcript shows the Hindi full stop as "." (hindi.plain_stops in server.say_line); the spoken text keeps "।".
def SHOWN(text):
    return hindi.plain_stops(text)


def test_devanagari_mail_request_gets_a_hindi_reply(env, inbox, no_model):
    ask(env, "कोई नया मेल आया है क्या")
    assert friday_lines(env) == [SHOWN(HINDI_MAIL)]
    assert not any(SENTINEL in line or "Sam" in line for line in friday_lines(env))


def test_english_mail_request_gets_an_english_reply(env, inbox, no_model):
    ask(env, "check my mail")
    assert friday_lines(env) == [
        "You have 2 mails in your inbox today, 1 unread. 1 of them is promotions or social. "
        "Senders and subjects are on the screen. 1 is from LinkedIn. Say show my LinkedIn mail to see them."]


def test_devanagari_calendar_request_gets_a_hindi_reply(env, events, no_model):
    ask(env, "आज की मीटिंग बताओ")
    assert friday_lines(env) == [SHOWN("आज आपके 2 इवेंट हैं, 9:00 am बजे, और 1 पूरे दिन के। उनके नाम स्क्रीन पर हैं।")]


def test_picked_hindi_mail_request_gets_a_hindi_reply(env, inbox, no_model, monkeypatch):
    monkeypatch.setattr(settings, "understand_wordings", lambda: True)
    monkeypatch.setattr(intent, "pick", lambda text, now=None: ("show_mail", {"which": "today"}))
    ask(env, "मेरे पास नए मेल हैं क्या")
    assert friday_lines(env) == [SHOWN(HINDI_MAIL)]


def test_picked_english_mail_request_gets_an_english_reply(env, inbox, no_model, monkeypatch):
    monkeypatch.setattr(settings, "understand_wordings", lambda: True)
    monkeypatch.setattr(intent, "pick", lambda text, now=None: ("show_mail", {"which": "today"}))
    ask(env, "what came in today")
    assert friday_lines(env) == [
        "You have 2 mails in your inbox today, 1 unread. 1 of them is promotions or social. "
        "Senders and subjects are on the screen. 1 is from LinkedIn. Say show my LinkedIn mail to see them."]
