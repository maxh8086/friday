"""
The check-first offer, the patterns and the lines (google_offer.py): which unclear mail or calendar questions get
"Shall I check now?", the never-offered wordings, the search word, and the sentences in English and Hindi.
Made-up senders only (Sam, the bank). Pure functions: no network, no model, no store.
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import google_offer   # noqa: E402

NOW = 1_800_000_000.0   # a fixed moment for the "last checked" lines


def offer(text):
    found = google_offer.match(text)
    return None if found is None else (found.service, found.word, found.other_day)


# ---------------------------------------------------------------------------
# match: which questions get the offer, and the search word
# ---------------------------------------------------------------------------
def test_unclear_mail_questions_without_a_word_are_offered():
    for text in ["any reply in my mail?", "is there something new in my inbox today",
                 "क्या कोई ज़रूरी मेल आया"]:
        assert offer(text) == ("mail", "", False), text


def test_a_roman_hindi_question_names_its_word():
    assert offer("bank se koi mail aaya?") == ("mail", "bank", False)


def test_mail_questions_with_a_sender_or_word_are_offered_with_that_word():
    assert offer("anything from the bank?") == ("mail", "bank", False)
    assert offer("did Sam reply?") == ("mail", "Sam", False)
    assert offer("did Sam write") == ("mail", "Sam", False)
    assert offer("did Sam send anything") == ("mail", "Sam", False)
    assert offer("heard from Sam") == ("mail", "Sam", False)
    assert offer("anything from linkedin in my inbox") == ("mail", "linkedin", False)


def test_calendar_questions_about_your_day_are_offered():
    for text in ["am I busy", "do I have time at 4", "is there a meeting for me today",
                 "when is my appointment"]:
        assert offer(text) == ("calendar", "", False), text


def test_a_calendar_question_about_another_day_is_offered_as_other_day():
    assert offer("am I busy on Friday?") == ("calendar", "", True)
    assert offer("do I have time tomorrow at 3") == ("calendar", "", True)


def test_ordinary_requests_with_a_trigger_word_are_not_offered():
    for text in ["write an email to Sam", "draft a reply to that mail", "how do I archive mail",
                 "how do I set up email on my phone", "what is a calendar invite", "send a mail to Sam",
                 "schedule a meeting with Sam", "schedule a meeting", "remind me about the meeting",
                 "explain the mail from Sam", "what does Sam's mail say", "is meditation on your calendar of habits",
                 "what's the weather"]:
        assert offer(text) is None, text


def test_a_pronoun_or_a_day_in_a_mail_question_is_not_offered():
    for text in ["did you reply", "did he send anything", "anything from yesterday's match",
                 "did Sam send anything yesterday"]:
        assert offer(text) is None, text


def test_general_questions_about_mail_or_writing_are_not_offered():
    for text in ["is there a way to set up email on my phone", "any tips for writing emails",
                 "is there a good email app", "did Shakespeare write Hamlet", "did India send a probe to the moon"]:
        assert offer(text) is None, text


def test_a_long_request_is_never_offered():
    assert offer("did Sam reply " + "to the long message " * 8) is None


# ---------------------------------------------------------------------------
# the lines
# ---------------------------------------------------------------------------
def test_ago_says_how_long_ago_in_plain_words():
    assert google_offer.ago(NOW - 30, NOW) == "just now"
    assert google_offer.ago(NOW - 60, NOW) == "1 minute ago"
    assert google_offer.ago(NOW - 2400, NOW) == "40 minutes ago"
    assert google_offer.ago(NOW - 7200, NOW) == "2 hours ago"


def test_ago_gives_a_weekday_within_a_week_and_a_date_after_that():
    weekday = google_offer.ago(NOW - 3 * 86400, NOW)
    assert weekday.startswith("on ") and weekday[3:] in (
        "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    moment = time.localtime(NOW - 10 * 86400)
    assert google_offer.ago(NOW - 10 * 86400, NOW) == f"on {moment.tm_mday} {time.strftime('%B', moment)}"


def test_ago_is_none_when_never_checked():
    assert google_offer.ago(None, NOW) is None


def test_the_question_says_never_checked_or_when():
    assert google_offer.question("mail", None, NOW, False) == "I haven't checked your mail yet. Shall I check now?"
    assert google_offer.question("mail", NOW - 2400, NOW, False) == (
        "I last checked your mail 40 minutes ago. Shall I check now?")
    assert google_offer.question("calendar", None, NOW, False) == (
        "I haven't checked your calendar yet. Shall I check now?")


def test_the_question_in_hindi_is_devanagari():
    line = google_offer.question("mail", None, NOW, True)
    assert "मेल" in line and "?" in line and "I haven't" not in line


def test_found_lines_count_the_mails_for_the_word():
    assert google_offer.found_line("bank", 2, False, False) == (
        'I found 2 mails in your inbox for "bank". They\'re on the screen.')
    assert google_offer.found_line("bank", 1, False, False) == (
        'I found 1 mail in your inbox for "bank". They\'re on the screen.')
    assert google_offer.found_line("bank", 0, False, False) == 'I found no mail in your inbox for "bank".'
    assert google_offer.found_line("bank", 2, True, False) == (
        'I found more than 2 mails in your inbox for "bank". They\'re on the screen.')


def test_declined_and_the_other_day_line_in_both_languages():
    assert google_offer.declined(False) == "Okay."
    assert google_offer.declined(True) == "ठीक है।"
    assert google_offer.CALENDAR_DAY == "I can only read today's calendar for now."
    assert google_offer.CALENDAR_DAY_HI.startswith("मैं")
