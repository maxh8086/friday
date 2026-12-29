"""
Mail groups (v0.2.53, mail_groups.py): the fixed sorting rules, the local model's share, the secret subjects that never
reach it, the spoken group and action phrases, the sentences in English and Hindi, and Skip in mail_actions.
Made-up senders and subjects only (example.com, Example Bank, City Hospital). No network, no model: llama.call is faked.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import mail_groups      # noqa: E402
import mail_actions     # noqa: E402
import mail_habits      # noqa: E402
import google_auth      # noqa: E402
import intent           # noqa: E402
import llama            # noqa: E402
import turnlog          # noqa: E402


def row(sender, subject, address=None, category="main", linkedin=False):
    return {"id": f"id-{abs(hash((sender, subject))) % 10**8}", "sender": sender,
            "address": address or f"{sender.lower().replace(' ', '')}@example.com", "subject": subject,
            "category": category, "linkedin": linkedin, "unread": True, "inbox": True, "labels": []}


# ---------------------------------------------------------------------------
# Fixed rules: classify
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("sender, subject, group", [
    ("Example Bank", "Your statement for March", "bank"),
    ("Shop Desk", "Amount debited from your account", "bank"),
    ("Alerts", "UPI payment received", "bank"),
    ("Ledger", "Your account balance update", "bank"),
    ("Example Bank", "Hello there", "bank"),                 # sender rule
    ("Power Co", "Your electricity bill is ready", "bills"),
    ("Shop Desk", "Invoice 442 for March", "bills"),
    ("Shop Desk", "Payment due on 5 April", "bills"),
    ("Telecom", "Recharge successful", "bills"),
    ("Water Board", "Notice", "bills"),                      # sender rule
    ("City Hospital", "Your visit summary", "health"),       # sender rule
    ("Clinic Desk", "Lab report is ready", "health"),
    ("Dr Mehta", "Your prescription for May", "health"),
    ("Booking", "Appointment with Dr Rao confirmed", "health"),
    ("Friend", "Lunch on Sunday", None),
])
def test_classify_fixed_rules(sender, subject, group):
    assert mail_groups.classify(row(sender, subject)) == group


def test_classify_subject_beats_sender_and_bank_beats_bills():
    assert mail_groups.classify(row("Example Bank", "Your bill statement")) == "bank"


def test_classify_gmail_categories_come_after_the_subject_and_sender_rules():
    assert mail_groups.classify(row("Shop", "Weekend sale", category="promotions")) == "promotions"
    assert mail_groups.classify(row("Club", "You were tagged", category="social")) == "social"
    assert mail_groups.classify(row("Example Bank", "Weekend sale", category="promotions")) == "promotions"


def test_classify_linkedin_comes_first():
    assert mail_groups.classify(row("Example Bank", "statement", linkedin=True)) == "linkedin"


def test_classify_is_case_insensitive():
    assert mail_groups.classify(row("Friend", "YOUR STATEMENT")) == "bank"


@pytest.mark.parametrize("subject", ["Your one-time code", "OTP 4411", "Verification code", "Your passcode",
                                     "Password reset", "Security code for sign-in", "Log in code", "Sign in alert",
                                     "ओटीपी 4411", "पासवर्ड बदलें"])
def test_is_secret_subjects(subject):
    assert mail_groups.is_secret(subject) is True


@pytest.mark.parametrize("subject", ["Your statement for March", "Lunch on Sunday", "Invoice 442"])
def test_is_not_secret(subject):
    assert mail_groups.is_secret(subject) is False


# ---------------------------------------------------------------------------
# sort: order kept, every group present, the local model's share
# ---------------------------------------------------------------------------
class FakeModel:
    """Answers the sorting call from a table: the numbered lines are read back, each number gets a group."""

    def __init__(self, answer=None, ready=True):
        self.calls = []
        self.answer = answer
        self.ready = ready

    def __call__(self, path, body=None, timeout=10):
        self.calls.append((path, body, timeout))
        if path == "/v1/models":
            return {}
        if self.answer is not None:
            content = self.answer(body)
        else:
            content = json.dumps({"g": []})
        return {"choices": [{"message": {"content": content}}]}


@pytest.fixture
def model(monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr(llama, "call", fake)
    monkeypatch.setattr(intent, "model_ready", lambda: True)
    return fake


def test_sort_keeps_every_group_and_the_order_inside_each(monkeypatch, model):
    monkeypatch.setattr(intent, "model_ready", lambda: False)
    mails = [row("Example Bank", "Statement 1"), row("Friend", "Lunch"), row("Example Bank", "Statement 2")]
    grouped = mail_groups.sort(mails)
    assert list(grouped) == list(mail_groups.GROUPS)
    assert [m["subject"] for m in grouped["bank"]] == ["Statement 1", "Statement 2"]
    assert [m["subject"] for m in grouped["other"]] == ["Lunch"]
    assert all(grouped[g] == [] for g in mail_groups.GROUPS if g not in ("bank", "other"))


def test_unplaced_mails_go_to_the_model_once_as_numbered_data(monkeypatch, model):
    model.answer = lambda body: json.dumps({"g": ["b", "h"]})
    mails = [row("Ravi", "Your room is ready"), row("Meera", "Dinner plan")]
    grouped = mail_groups.sort(mails)
    assert [m["subject"] for m in grouped["bills"]] == ["Your room is ready"]
    assert [m["subject"] for m in grouped["health"]] == ["Dinner plan"]
    calls = [c for c in model.calls if c[0] == "/v1/chat/completions"]
    assert len(calls) == 1
    body = calls[0][1]
    text = json.dumps(body["messages"])
    assert "1. Ravi | Your room is ready" in text
    assert "2. Meera" in text
    assert "data" in body["messages"][0]["content"].lower() and "never" in body["messages"][0]["content"].lower()
    assert body["temperature"] == 0
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["model"] == mail_groups.settings.DEFAULT_LOCAL_MODEL
    assert "max_tokens" not in body
    assert body["response_format"]["type"] == "json_schema"
    answer = body["response_format"]["json_schema"]["schema"]["properties"]["g"]
    assert answer["minItems"] == answer["maxItems"] == 2          # one letter per mail: short and quick to write
    assert calls[0][2] == 8


def test_at_most_thirty_unplaced_mails_reach_the_model_and_the_rest_are_other(monkeypatch, model):
    model.answer = lambda body: json.dumps({"g": []})
    mails = [row(f"Person {n}", f"Note {n}") for n in range(35)]
    grouped = mail_groups.sort(mails)
    calls = [c for c in model.calls if c[0] == "/v1/chat/completions"]
    text = json.dumps(calls[0][1]["messages"])
    assert "30. Person 29" in text and "31. " not in text
    assert len(grouped["other"]) == 35


def test_secret_subjects_never_reach_the_model(monkeypatch, model):
    model.answer = lambda body: json.dumps({"g": ["o"]})
    mails = [row("Service", "Your one-time code 4411"), row("Friend", "Lunch")]
    grouped = mail_groups.sort(mails)
    text = json.dumps([c[1] for c in model.calls if c[0] == "/v1/chat/completions"])
    assert "one-time code" not in text and "Service" not in text
    assert [m["subject"] for m in grouped["other"]] == ["Your one-time code 4411", "Lunch"]


@pytest.mark.parametrize("answer", ["not json", json.dumps({"g": ["x"]}),
                                    json.dumps({"g": ["k", "k"]}), ""])
def test_a_bad_answer_puts_the_mail_in_other(monkeypatch, model, answer):
    model.answer = lambda body: answer
    grouped = mail_groups.sort([row("Friend", "Lunch")])
    assert [m["subject"] for m in grouped["other"]] == ["Lunch"]


def test_a_failing_model_puts_the_mail_in_other(monkeypatch, model):
    def broken(path, body=None, timeout=10):
        if path == "/v1/models":
            return {}
        raise OSError("no server")
    monkeypatch.setattr(llama, "call", broken)
    grouped = mail_groups.sort([row("Friend", "Lunch")])
    assert [m["subject"] for m in grouped["other"]] == ["Lunch"]


def test_no_model_call_when_the_model_is_not_loaded(monkeypatch, model):
    monkeypatch.setattr(intent, "model_ready", lambda: False)
    mail_groups.sort([row("Friend", "Lunch")])
    assert [c for c in model.calls if c[0] == "/v1/chat/completions"] == []


def test_the_model_check_is_public_in_intent():
    assert callable(intent.model_ready)
    assert not hasattr(intent, "_model_ready")


# ---------------------------------------------------------------------------
# Spoken group requests
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text, group", [
    ("let's check banking mails first", "bank"),
    ("lets check my bank mails", "bank"),
    ("show me the bill emails first", "bills"),
    ("read health mail", "health"),
    ("open the social mails", "social"),
    ("let's see promotional emails first", "promotions"),
    ("see my linkedin mails", "linkedin"),
    ("other mails first", "other"),
    ("bank mails first", "bank"),
    ("social media mails first", "social"),
    ("pehle bank mail dikhao", "bank"),
    ("bank ke mail pehle dikhao", "bank"),
    ("Friday, let's check banking mails first", "bank"),
    ("पहले बैंक के मेल दिखाओ", "bank"),
    ("बिल के ईमेल बताओ", "bills"),
    ("सोशल के मेल पहले दिखाओ", "social"),
])
def test_group_requests(text, group):
    assert mail_groups.request(text) == group


@pytest.mark.parametrize("text", ["next", "next group", "next mails", "अगला", "Next."])
def test_next_requests(text):
    assert mail_groups.request(text) == "next"


@pytest.mark.parametrize("text", ["check my mail", "clean up my mail",
                                  "what's the weather", "archive these", "bank statement for March"])
def test_other_requests_are_not_groups(text):
    assert mail_groups.request(text) is None


def test_first_only_takes_just_the_first_form():
    assert mail_groups.request("bank mails first", first_only=True) == "bank"
    assert mail_groups.request("let's check banking mails first", first_only=True) is None


# ---------------------------------------------------------------------------
# Spoken actions on the shown group
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text, action", [
    ("archive these", "archive"), ("archive them", "archive"), ("archive all", "archive"),
    ("archive these mails", "archive"),
    ("trash these", "trash"), ("delete them", "trash"), ("trash these mails", "trash"),
    ("mark these as read", "read"), ("mark them read", "read"),
    ("skip these", "skip"), ("skip them", "skip"), ("skip these mails", "skip"),
    ("inhe archive karo", "archive"), ("inhe delete karo", "trash"), ("inhe chhod do", "skip"),
    ("इन्हें आर्काइव करो", "archive"), ("इन्हें हटाओ", "trash"), ("इन्हें पढ़ा हुआ करो", "read"),
    ("इन्हें छोड़ दो", "skip"),
])
def test_action_phrases(text, action):
    assert mail_groups.action(text) == action


@pytest.mark.parametrize("text", ["archive my mail", "delete everything", "skip", "archive these two bank mails"])
def test_other_phrases_are_not_actions(text):
    assert mail_groups.action(text) is None


# ---------------------------------------------------------------------------
# Sentences
# ---------------------------------------------------------------------------
def test_shown_and_empty_sentences():
    assert mail_groups.shown_line("bank", 1, False) == "1 bank mail today. It is on the screen."
    assert mail_groups.shown_line("bills", 3, False) == "3 bill mails today. They are on the screen."
    assert mail_groups.shown_line("bank", 1, True) == "आज 1 बैंक मेल है। वह स्क्रीन पर है।"
    assert mail_groups.shown_line("bills", 2, True) == "आज 2 बिल मेल हैं। वे स्क्रीन पर हैं।"
    assert mail_groups.empty_line("health", False) == "There is no health mail today."
    assert mail_groups.empty_line("health", True) == "आज कोई सेहत मेल नहीं है।"


def test_ask_sentences_with_protected_and_skip():
    assert mail_groups.ask_line("archive", "social", 8, 0, False) == "Archive 8 social mails?"
    assert mail_groups.ask_line("trash", "bank", 2, 1, False) == "Move 2 bank mails to Trash? 1 protected one stays."
    assert mail_groups.ask_line("read", "bills", 1, 0, False) == "Mark 1 bill mail read?"
    assert mail_groups.ask_line("skip", "promotions", 4, 0, False) == "Skip 4 promotional mails?"
    assert mail_groups.ask_line("trash", "bank", 2, 1, True) == "2 बैंक मेल Trash में डालूँ? 1 सुरक्षित मेल रहेंगे।"
    assert mail_groups.ask_line("skip", "social", 3, 0, True) == "3 सोशल मेल छोड़ दूँ?"


def test_done_sentences_with_failed_and_left():
    assert mail_groups.done_line("archive", 2, 0, False) == "Archived 2 mails."
    assert mail_groups.done_line("trash", 1, 2, False) == "Moved 1 mail to Trash. 2 could not be changed."
    assert mail_groups.done_line("read", 3, 0, True) == "3 मेल पढ़े हुए कर दिए।"
    assert mail_groups.done_line("skip", 4, 0, False) == "Skipped 4 mails."
    assert mail_groups.done_line("skip", 2, 1, True) == "2 मेल छोड़ दिए। 1 नहीं बदले जा सके।"
    assert mail_groups.left_line({"bills": 2, "social": 8}, False) == " Left: 2 bill, 8 social."
    assert mail_groups.left_line({}, False) == " Nothing else is left today."
    assert mail_groups.left_line({"bills": 2, "social": 8}, True) == " बाकी: 2 बिल, 8 सोशल।"
    assert mail_groups.left_line({}, True) == " आज और कुछ बाकी नहीं है।"
    assert mail_groups.no_line(False) == "Nothing was changed."
    assert mail_groups.no_line(True) == "कुछ नहीं बदला।"


# ---------------------------------------------------------------------------
# Skip, in mail_actions: no Google call, no habit count, undone without a call
# ---------------------------------------------------------------------------
@pytest.fixture
def skips(monkeypatch, tmp_path):
    monkeypatch.setattr(mail_actions, "LOG_FILE", tmp_path / "google_actions.bin")
    noted, calls = [], []
    monkeypatch.setattr(mail_habits, "note_friday", lambda ids, now=None: noted.append(list(ids)))

    def no_google(*args, **kwargs):
        calls.append(args)
        raise AssertionError("Skip called Google")
    monkeypatch.setattr(google_auth, "post", no_google)
    monkeypatch.setattr(google_auth, "api", no_google)
    return SimpleNamespaceLike(noted=noted, calls=calls)


class SimpleNamespaceLike:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def test_skip_records_without_google_or_habit_counts(skips):
    mails = [{"id": "m1", "inbox": True, "unread": True}, {"id": "m2", "inbox": True, "unread": False}]
    done, failed = mail_actions.apply("skip", mails, "batch-1")
    assert done == ["m1", "m2"] and failed == []
    assert skips.noted == [] and skips.calls == []
    assert mail_actions.skipped_ids() == {"m1", "m2"}


def test_skip_is_not_recorded_twice(skips):
    mails = [{"id": "m1", "inbox": True, "unread": True}]
    mail_actions.apply("skip", mails, "batch-1")
    done, _ = mail_actions.apply("skip", mails, "batch-2")
    assert done == []
    assert len([e for e in mail_actions._load() if e["action"] == "skip"]) == 1


def test_undo_puts_a_skipped_mail_back_without_a_call(skips):
    mails = [{"id": "m1", "inbox": True, "unread": True}]
    mail_actions.apply("skip", mails, "batch-1")
    count, failed = mail_actions.undo("last")
    assert (count, failed) == (1, 0)
    assert mail_actions.skipped_ids() == set()
    assert skips.calls == [] and skips.noted == []


def test_skip_is_kept_in_the_list_under_its_own_action_name(skips):
    mail_actions.apply("skip", [{"id": "m1", "inbox": True, "unread": True}], "batch-1")
    assert [action for _, action, _ in mail_actions.ours(0)] == ["skip"]


# ---------------------------------------------------------------------------
# Version
# ---------------------------------------------------------------------------
def test_turnlog_version_is_0_2_53():
    assert turnlog.VERSION == "0.2.53"


@pytest.mark.parametrize("subject", ["Your code is 482910", "482910 is your login code", "Use code 5521 to continue",
                                     "Your new PIN"])
def test_a_subject_holding_a_code_is_secret(subject):
    assert mail_groups.is_secret(subject)


@pytest.mark.parametrize("subject", ["Code review moved to Monday", "Your order 482910 has shipped"])
def test_a_number_or_the_word_code_alone_is_not_secret(subject):
    assert not mail_groups.is_secret(subject)
