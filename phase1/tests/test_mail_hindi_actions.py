"""
Hindi and Hinglish mail actions: "इस मेल को डिलीट कर दो" and "ise delete karo" act on the mail on the screen, as "delete
this mail" does. A plural ("इन्हें", "inhe") is the group form (mail_groups). A question or a negation is not an action,
and a reminder or a task is never taken for a mail. With no mail on the screen, an action that names a mail gets one
fixed sentence: say "check my mail" first. Nothing here changes Gmail; the yes or no question is unchanged.
"""

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import google_auth      # noqa: E402
import mail_followup    # noqa: E402
import mail_groups      # noqa: E402
import reminders        # noqa: E402
import server           # noqa: E402
import settings         # noqa: E402


# ---------------------------------------------------------------------------
# Singular: the mail on the screen
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text, name", [
    ("इसे डिलीट कर दो", "trash"),
    ("इस मेल को डिलीट कर दो", "trash"),
    ("ये मेल को डिलीट करो", "trash"),
    ("यह ईमेल को हटा दो", "trash"),
    ("इस मेल को डिलीट कर दीजिए", "trash"),
    ("डिलीट करो", "trash"),
    ("इसे हटाओ", "trash"),
    ("इस मेल को डिलीट कर दो।", "trash"),
    ("इस मेल को आर्काइव करो", "archive"),
    ("इसे आर्काइव कर दो", "archive"),
    ("आर्काइव कर दो", "archive"),
    ("इस मेल को पढ़ा हुआ करो", "read"),
    ("इसे पढ़ा हुआ कर दो", "read"),
    ("इसे छोड़ दो", "skip"),
    ("इस मेल को छोड़ दीजिए", "skip"),
    ("ise delete karo", "trash"),
    ("ise delete kar do", "trash"),
    ("is mail ko delete karo", "trash"),
    ("yeh mail ko delete kar do", "trash"),
    ("ise trash karo", "trash"),
    ("ise hata do", "trash"),
    ("ise archive kar do", "archive"),
    ("is mail ko archive karo", "archive"),
    ("ise padha hua karo", "read"),
    ("is mail ko padha hua kar do", "read"),
    ("ise chhod do", "skip"),
    ("is mail ko chhod dijiye", "skip"),
])
def test_a_hindi_or_hinglish_action_on_the_mail_on_screen(text, name):
    assert mail_followup.request(text) == ("action", name)


@pytest.mark.parametrize("text", [
    "मत डिलीट करो",
    "इस मेल को मत डिलीट करो",
    "डिलीट कैसे करूँ",
    "इसे डिलीट कैसे करें",
    "ise delete mat karo",
    "ise delete karna hai kya",
])
def test_a_question_or_a_negation_is_not_an_action(text):
    assert mail_followup.request(text) is None


@pytest.mark.parametrize("text", [
    "delete this reminder",
    "delete the reminder call mum",
    "इस रिमाइंडर को डिलीट कर दो",
    "हटाओ यह रिमाइंडर",
    "delete the task buy milk",
    "इस काम को डिलीट कर दो",
])
def test_a_reminder_or_a_task_is_never_taken_for_a_mail(text):
    assert mail_followup.request(text) is None
    assert mail_followup.names_mail_action(text) is False


def test_a_reminder_delete_still_reaches_the_reminders():
    assert reminders.is_request("delete the reminder call mum") is True


# ---------------------------------------------------------------------------
# Plural: the group form (mail_groups)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text, name", [
    ("इन्हें डिलीट कर दो", "trash"),
    ("इन मेल को डिलीट कर दो", "trash"),
    ("इन मेलों को हटाओ", "trash"),
    ("इन्हें आर्काइव कर दो", "archive"),
    ("इन्हें पढ़ा हुआ कर दो", "read"),
    ("इन्हें छोड़ दीजिए", "skip"),
    ("inhe delete kar do", "trash"),
    ("in mails ko delete karo", "trash"),
    ("in mails ko archive kar do", "archive"),
    ("in mails ko chhod do", "skip"),
])
def test_a_plural_action_is_a_group_action(text, name):
    assert mail_groups.action(text) == name


@pytest.mark.parametrize("text", ["डिलीट करो", "इस मेल को डिलीट कर दो", "ise delete karo"])
def test_a_bare_verb_or_a_singular_is_not_a_group_action(text):
    assert mail_groups.action(text) is None


# ---------------------------------------------------------------------------
# An action that names a mail, with no mail on the screen
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "इस मेल को डिलीट कर दो",
    "delete this mail",
    "is mail ko delete karo",
])
def test_an_action_that_names_a_mail_is_recognised_without_a_screen(text):
    assert mail_followup.names_mail_action(text) is True


@pytest.mark.parametrize("text", ["डिलीट करो", "delete it", "ise delete karo", "इसे डिलीट कर दो"])
def test_a_bare_action_without_a_mail_word_is_not_recognised(text):
    assert mail_followup.names_mail_action(text) is False


def test_the_check_first_sentence_is_english_and_hindi():
    assert "check my mail" in mail_followup.check_first(False)
    assert "check my mail" in mail_followup.check_first(True)


def bare_friday(monkeypatch, status="connected", personal=True):
    friday = server.Friday.__new__(server.Friday)
    friday.mail_focus = None
    monkeypatch.setattr(google_auth, "status", lambda: status if personal else "off")   # as the real status()
    monkeypatch.setattr(settings, "is_personal", lambda: personal)
    return friday


def test_with_no_mail_on_screen_the_named_action_asks_to_check_first(monkeypatch):
    friday = bare_friday(monkeypatch)
    assert friday._mail_followup_pick("इस मेल को डिलीट कर दो") == ("say", "check_first", 0)
    assert friday._mail_followup_pick("delete this mail") == ("say", "check_first", 0)


def test_a_bare_action_with_no_mail_on_screen_is_left_as_it_is(monkeypatch):
    friday = bare_friday(monkeypatch)
    assert friday._mail_followup_pick("डिलीट करो") is None


def test_the_check_first_line_needs_a_personal_profile_and_a_connected_google(monkeypatch):
    assert bare_friday(monkeypatch, personal=False)._mail_followup_pick("इस मेल को डिलीट कर दो") is None
    assert bare_friday(monkeypatch, status="off")._mail_followup_pick("delete this mail") is None


def test_with_a_fresh_mail_on_screen_the_hindi_action_asks_yes_or_no(monkeypatch):
    friday = bare_friday(monkeypatch)
    mail = {"id": "m1", "sender": "Bank", "subject": "Statement", "inbox": True, "unread": True}
    friday.mail_focus = {"mails": [mail], "current": mail, "at": time.monotonic(), "gone": set()}
    assert friday._mail_followup_pick("इस मेल को डिलीट कर दो") == ("ask", "trash", mail)
