"""
Mail follow-ups (v0.2.63): while mail is on the screen, "read the second one", "tell me more", "next one", "read the one
about the electricity bill", "archive it" and "delete it" act on that mail. The pure matching (mail_followup.py) is tested
first, then the server: the explanation is private (no mail text stored or logged), an action asks yes or no and only
that one mail changes, a protected mail is not trashed, the context ends with an unrelated request or after 180 s, and
the picker's explain_mail prefers the mails on the screen. Fake Gmail, fake local model, made-up senders, example.com only.
"""

import asyncio
import base64
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import server          # noqa: E402
import calendar_read   # noqa: E402
import daily           # noqa: E402
import google_auth     # noqa: E402
import intent         # noqa: E402
import local_chat     # noqa: E402
import llama          # noqa: E402
import mail           # noqa: E402
import mail_actions   # noqa: E402
import mail_followup  # noqa: E402
import mail_groups    # noqa: E402
import mail_habits    # noqa: E402
import settings       # noqa: E402
from google_fakes import install, connect, json_reply   # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402
from test_google_server import ask, views, friday_lines, no_model, folders, every_file_text, SENTINEL   # noqa: F401,E402


def b64(text):
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii")


# id: (sender, subject, body text, labels)
INBOX = {
    "f1": ("Example Bank <alerts@example.com>", "Your account balance for March",
           f"Your balance is Rs. 900. {SENTINEL}", ["INBOX", "UNREAD"]),
    "f2": ("Example Bank <alerts@example.com>", "Card transaction alert",
           "A card was used at a shop.", ["INBOX", "UNREAD"]),
    "f3": ("Example Bank <alerts@example.com>", "Statement for February",
           "Your statement is ready.", ["INBOX", "UNREAD"]),
    "f4": ("Power Co <bills@example.com>", "Your electricity bill",
           "Your bill is Rs. 500, due on 5 January.", ["INBOX", "UNREAD", "STARRED"]),
    "f5": ("Friend <friend@example.com>", "Lunch on Sunday",
           "Shall we eat at one?", ["INBOX", "UNREAD"]),
}


class Inbox:
    """Fake Gmail: today's inbox (every mail is listed), the full text of each mail, and changes to labels."""

    def __init__(self, mails):
        self.mails = {k: (s, subj, text, list(labels)) for k, (s, subj, text, labels) in mails.items()}
        self.posts = []
        self.fake = None

    def list_reply(self, url):
        if "in%3Asent" in url:
            return json_reply({})
        return json_reply({"messages": [{"id": k, "threadId": k} for k in self.mails]})

    def responder(self, method, url, headers, body):
        if method == "POST":
            self.posts.append((url, body))
            mid = url.rpartition("/")[0].rpartition("/")[2]
            action = url.rpartition("/")[2]
            labels = self.mails[mid][3]
            if action == "trash":
                labels[:] = ["TRASH"]
            elif action == "modify":
                payload = json.loads(body)
                labels[:] = [x for x in labels + payload.get("addLabelIds", [])
                             if x not in payload.get("removeLabelIds", [])]
            return json_reply({"id": mid})
        mid = url.split("/")[-1].split("?")[0]
        sender, subject, text, labels = self.mails[mid]
        if "format=full" in url:
            payload = {"mimeType": "text/plain", "filename": "", "headers": [], "body": {"data": b64(text)}}
            return json_reply({"id": mid, "payload": payload, "labelIds": labels})
        return json_reply({"id": mid, "labelIds": labels, "internalDate": "1767000000000",
                           "payload": {"headers": [{"name": "From", "value": sender},
                                                   {"name": "Subject", "value": subject}]}})

    def mail_id(self, subject):
        return next(k for k, v in self.mails.items() if v[1] == subject)

    def labels(self, subject):
        return self.mails[self.mail_id(subject)][3]


@pytest.fixture
def box(env, monkeypatch, tmp_path):
    monkeypatch.setattr(mail_actions, "LOG_FILE", tmp_path / "google" / "google_actions.bin")
    monkeypatch.setattr(daily, "STATE_FILE", tmp_path / "data" / "daily.json")
    monkeypatch.setattr(google_auth, "RETRY_WAITS", (0, 0, 0))
    monkeypatch.setattr(mail_habits, "note_friday", lambda ids, now=None: None)
    monkeypatch.setattr(intent, "model_ready", lambda: True)
    monkeypatch.setattr(intent, "pick", lambda text, now=None: ("skipped", {}))
    monkeypatch.setattr(settings, "understand_wordings", lambda: True)
    monkeypatch.setattr(mail_groups, "_ask_model", lambda rows: {})   # the fixed rules place these mails
    fake = install(monkeypatch)
    connect()
    fake.route(calendar_read.CALENDAR_URL, lambda m, u, h, b: json_reply({"items": []}))
    inbox = Inbox(INBOX)
    fake.routes.insert(0, (mail.LIST_URL + "?", lambda m, u, h, b: inbox.list_reply(u)))
    fake.routes.insert(1, (mail.LIST_URL + "/", inbox.responder))
    inbox.fake = fake
    return inbox


@pytest.fixture
def model(monkeypatch):
    state = {"answer": "Your balance is Rs. 900.", "calls": []}

    def call(path, body=None, timeout=10):
        state["calls"].append(body)
        return {"choices": [{"message": {"content": state["answer"]}}]}
    monkeypatch.setattr(llama, "call", call)
    return state


def subjects(view):
    return [row["main"] for row in view["rows"]]


def last_view(env):
    return views(env)[-1]


def show_bank(env):
    """Opens the bank group (three mails) and returns its subjects in screen order."""
    ask(env, "let's check banking mails first")
    return subjects(views(env)[-1])


def changes(inbox):
    return [(url, body) for url, body in inbox.posts if url != google_auth.TOKEN_URL]


# ---------------------------------------------------------------------------
# The matching (no server)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text, expected", [
    ("read the second one", ("nth", 1)),
    ("explain the second one", ("nth", 1)),
    ("the second one", ("nth", 1)),
    ("second mail", ("nth", 1)),
    ("show me the second one", ("nth", 1)),
    ("read the first mail", ("nth", 0)),
    ("read the tenth one", ("nth", 9)),
    ("read the 2nd one", ("nth", 1)),
    ("read number 3", ("nth", 2)),
    ("what is the last one about", ("nth", -1)),
    ("what does the first mail say", ("nth", 0)),
    ("pehla mail padho", ("nth", 0)),
    ("dusra mail kholo", ("nth", 1)),
    ("teesra mail batao", ("nth", 2)),
    ("aakhri mail samjhao", ("nth", -1)),
    ("दूसरा ईमेल पढ़ो", ("nth", 1)),
    ("पहला मेल खोलो", ("nth", 0)),
    ("आखिरी मेल समझाओ", ("nth", -1)),
    ("पहली मेल पढ़ो", ("nth", 0)),
])
def test_an_ordinal_picks_a_mail_on_the_screen(text, expected):
    assert mail_followup.request(text) == expected


@pytest.mark.parametrize("text, words", [
    ("read the one about the electricity bill", "electricity bill"),
    ("open the mail about rent", "rent"),
    ("explain the bank one", "bank"),
    ("read the one from Meera", "meera"),
    ("the mail from Meera", "meera"),
    ("meera wala mail padho", "meera"),
    ("मीरा वाला मेल पढ़ो", "मीरा"),
])
def test_a_name_or_subject_picks_a_mail(text, words):
    assert mail_followup.request(text) == ("about", words)


@pytest.mark.parametrize("text", [
    "read it", "read that mail", "open it", "explain it", "explain that mail", "explain this",
    "tell me more", "tell me more about it", "what does it say", "what is it about", "what is in it",
    "इसमें क्या लिखा है", "और बताओ", "इसे पढ़ो", "isme kya likha hai", "aur batao",
])
def test_it_means_the_mail_on_the_screen(text):
    assert mail_followup.request(text) == ("it",)


@pytest.mark.parametrize("text", ["next one", "next mail", "read the next one", "agla mail", "अगला मेल"])
def test_next_moves_to_the_next_mail(text):
    assert mail_followup.request(text) == ("next",)


@pytest.mark.parametrize("text, name", [
    ("archive it", "archive"), ("archive that mail", "archive"), ("delete it", "trash"), ("trash it", "trash"),
    ("mark it as read", "read"), ("skip it", "skip"), ("ise archive karo", "archive"),
    ("ise delete karo", "trash"), ("इसे आर्काइव करो", "archive"), ("इसे हटाओ", "trash"),
    ("इसे पढ़ा हुआ करो", "read"), ("इसे छोड़ दो", "skip"),
])
def test_an_action_on_the_mail_on_the_screen(text, name):
    assert mail_followup.request(text) == ("action", name)


@pytest.mark.parametrize("text", [
    "second", "two", "next", "next group", "what time is it", "read the second chapter of my book",
    "tell me a joke", "archive these", "skip these", "remind me to call Meera",
])
def test_ordinary_requests_and_bare_words_are_not_follow_ups(text):
    assert mail_followup.request(text) is None


def mails_for_find():
    return [
        {"sender": "Power Co", "subject": "Your electricity bill", "category": "main"},
        {"sender": "Example Bank", "subject": "Card transaction alert", "category": "main"},
        {"sender": "Meera Kulkarni", "subject": "Bill for March", "category": "main"},
        {"sender": "Club", "subject": "You were tagged", "category": "social", "linkedin": False},
    ]


@pytest.mark.parametrize("words, expected", [
    ("electricity bill", [0]),
    ("card", [1]),
    ("bank", [1]),
    ("the Meera mail", [2]),
    ("bills", [0, 2]),
    ("bill", [0, 2]),
    ("nothing here", []),
    ("social", [3]),
])
def test_find_matches_the_words_on_sender_and_subject(words, expected):
    assert mail_followup.find(words, mails_for_find()) == expected


@pytest.mark.parametrize("text, expected", [
    ("what's the second one about", ("nth", 1)),
    ("what’s the second one about", ("nth", 1)),
    ("whats the second mail say", ("nth", 1)),
    ("what's it about", ("it",)),
    ("what’s in it", ("it",)),
    ("दूसरा वाला पढ़ो", ("nth", 1)),
    ("दूसरा पढ़ो", ("nth", 1)),
    ("आखिरी वाला मेल बताओ", ("nth", -1)),
    ("dusra wala padho", ("nth", 1)),
    ("pehla wala mail kholo", ("nth", 0)),
])
def test_contractions_wala_and_an_ordinal_with_a_verb_match(text, expected):
    assert mail_followup.request(text) == expected


@pytest.mark.parametrize("text", ["दूसरा", "dusra", "pehla", "दूसरा मेल"])
def test_a_bare_ordinal_still_does_not_match(text):
    assert mail_followup.request(text) is None


def test_company_is_an_ignored_word_in_find():
    rows = [{"sender": "City Power", "subject": "Your bill", "category": "main"}]
    assert mail_followup.find("power company", rows) == [0]
    assert mail_followup.request("open the power company mail") == ("about", "power company")


def test_sentences_in_english_and_hindi():
    assert mail_followup.which() == "Which one? Say the first, the second, or a name."
    assert mail_followup.only(2) == "There are only 2 on the screen."
    assert mail_followup.no_more() == "That was the last one on the screen."
    assert mail_followup.ask("archive", "Power Co", False) == "Archive the mail from Power Co?"
    assert mail_followup.ask("trash", "Power Co", False) == "Move the mail from Power Co to Trash?"
    assert mail_followup.ask("read", "Power Co", False) == "Mark the mail from Power Co read?"
    assert mail_followup.ask("skip", "Power Co", False) == "Skip the mail from Power Co?"
    assert mail_followup.protected() == "That mail is protected, so I won't delete it."
    assert mail_followup.which(True) != mail_followup.which()
    assert mail_followup.only(2, True) != mail_followup.only(2)
    assert mail_followup.no_more(True) != mail_followup.no_more()
    assert mail_followup.ask("archive", "Power Co", True) != mail_followup.ask("archive", "Power Co", False)
    assert mail_followup.protected(True) != mail_followup.protected()


# ---------------------------------------------------------------------------
# The server
# ---------------------------------------------------------------------------
def test_read_the_second_one_explains_that_mail_and_stores_no_text(env, box, model, folders, no_model):
    names = show_bank(env)
    ask(env, "read the second one")
    view = last_view(env)
    assert view["kind"] == "mail" and view["filter"] == "explain"
    assert view["explain"]["subject"] == names[1]
    assert view["explain"]["explanation"] == "Your balance is Rs. 900."
    assert friday_lines(env)[-1] == "The explanation is on the screen."
    body = view["explain"]["text"]
    assert body
    assert all(body not in json.dumps(m) for m in env.sent if m.get("type") == "transcript")
    for path_, text in every_file_text(folders, "google"):
        assert body not in text, path_


def test_tell_me_more_explains_the_same_mail(env, box, model, no_model):
    names = show_bank(env)
    ask(env, "read the second one")
    ask(env, "tell me more")
    assert last_view(env)["explain"]["subject"] == names[1]


def test_next_one_is_the_one_after_the_last_explained(env, box, model, no_model):
    names = show_bank(env)
    ask(env, "read the first one")
    ask(env, "next one")
    assert last_view(env)["explain"]["subject"] == names[1]
    ask(env, "next one")
    assert last_view(env)["explain"]["subject"] == names[2]
    ask(env, "next one")
    assert friday_lines(env)[-1] == "That was the last one on the screen."


def test_the_one_about_a_subject_picks_the_matching_mail(env, box, model, no_model):
    show_bank(env)
    ask(env, "read the one about the statement")
    assert last_view(env)["explain"]["subject"] == "Statement for February"


def test_several_mails_and_no_choice_asks_which_one(env, box, model, no_model):
    show_bank(env)
    ask(env, "read it")
    assert friday_lines(env)[-1] == "Which one? Say the first, the second, or a name."
    assert last_view(env)["filter"] == "group"                  # nothing was explained before a choice


def test_archive_it_asks_and_yes_changes_that_one_mail_only(env, box, model, no_model):
    names = show_bank(env)
    ask(env, "read the second one")
    ask(env, "archive it")
    sender = last_view(env)["explain"]["sender"]
    assert friday_lines(env)[-1] == f"Archive the mail from {sender}?"
    assert changes(box) == []
    ask(env, "yes")
    assert len(changes(box)) == 1
    assert "INBOX" not in box.labels(names[1])
    assert "INBOX" in box.labels(names[0]) and "INBOX" in box.labels(names[2])


def test_delete_it_on_a_protected_mail_says_so_and_changes_nothing(env, box, model, no_model):
    ask(env, "let's check bill mails first")
    ask(env, "read it")
    ask(env, "delete it")
    assert friday_lines(env)[-1] == "That mail is protected, so I won't delete it."
    assert changes(box) == []


def test_read_the_first_one_with_no_mail_on_screen_is_not_taken(env, box, no_model):
    assert env.j._mail_followup_pick("read the first one") is None
    assert env.j._mail_followup_pick("tell me more") is None
    assert [v for v in views(env) if v.get("filter") == "explain"] == []


def test_an_unrelated_request_ends_the_context(env, box, model, no_model):
    show_bank(env)
    assert env.j.mail_focus is not None
    ask(env, "what time is it")
    assert env.j.mail_focus is None
    assert env.j._mail_followup_pick("read the first one") is None


def test_after_three_minutes_the_context_is_gone(env, box, model, no_model):
    show_bank(env)
    env.j.mail_focus["at"] -= server.MAIL_FOCUS_SECONDS + 1
    assert env.j._mail_followup_pick("read the second one") is None


def test_after_the_daily_summary_read_the_first_one_works(env, box, model, no_model):
    ask(env, "daily summary")
    summary = [v for v in views(env) if v.get("kind") == "summary"][-1]
    mail_rows = [row["main"] for row in summary["rows"] if row["sub"] == "Mail"]
    assert mail_rows
    ask(env, "read the first one")
    assert last_view(env)["explain"]["subject"] == mail_rows[0]


def test_the_picker_explains_a_mail_on_the_screen_before_searching_gmail(env, box, model, monkeypatch, no_model):
    ask(env, "let's check bill mails first")
    monkeypatch.setattr(intent, "pick", lambda text, now=None: ("explain_mail", {"sender": "Power Co"}))
    ask(env, "explain Power Co's mail")
    assert last_view(env)["explain"]["subject"] == "Your electricity bill"
    searched = [url for _, url, _, _ in box.fake.calls if "from%3A" in url or "from:" in url]
    assert searched == []


def test_a_mail_archived_by_a_follow_up_leaves_the_list_on_the_screen(env, box, model, no_model):
    names = show_bank(env)
    ask(env, "read the first one")
    ask(env, "archive it")
    ask(env, "yes")
    assert "INBOX" not in box.labels(names[0])
    ask(env, "the second one")                  # the screen now holds the two mails left
    assert last_view(env)["explain"]["subject"] == names[2]


def test_next_after_an_archived_mail_reads_the_one_after_it(env, box, model, no_model):
    names = show_bank(env)
    ask(env, "read the first one")
    ask(env, "archive it")
    ask(env, "yes")
    ask(env, "next one")
    assert last_view(env)["explain"]["subject"] == names[1]


def test_a_calendar_request_drops_the_mail_on_the_screen(env, box, model, no_model):
    show_bank(env)
    ask(env, "what's on my calendar")
    assert env.j.mail_focus is None


def test_a_follow_up_action_does_not_add_the_left_line_of_an_older_group(env, box, model, no_model):
    show_bank(env)                              # a group session, with its table on the screen
    ask(env, "read the second one")             # the screen is now the explained mail's view
    ask(env, "archive it")
    ask(env, "yes")
    message = [m for m in env.sent if m.get("type") == "google_result"][-1]["message"]
    assert "Left" not in message


# ---------------------------------------------------------------------------
# After chat: a request a model answers keeps the mail on the screen
# ---------------------------------------------------------------------------
def test_a_chat_request_keeps_the_mail_on_screen(env, box, model, no_model, monkeypatch):
    show_bank(env)
    seen = []

    def chat(self, text, pending=None, yes=False, **kwargs):
        seen.append(text)
        return local_chat.Turn(reply="Here is a general answer about tea."), None
    monkeypatch.setattr(server.Friday, "_ask_local", chat)

    ask(env, "tell me about the history of tea")

    assert env.j.mail_focus is not None
    assert env.j._mail_followup_pick("tell me more") is not None
    assert all("balance" not in (t or "") for t in seen)      # the chat model never received the mail text


def test_a_web_search_yes_after_chat_keeps_the_mail_on_screen(env, box, model, no_model, monkeypatch):
    show_bank(env)

    def chat(self, text, pending=None, yes=False, **kwargs):
        if text is None:                                      # the yes: the search is made
            return local_chat.Turn(reply="Here is what I found about tea."), None
        return local_chat.Turn(reply=None, pending=local_chat.Pending(
            text=text, model="m", messages=[], query="history of tea")), None
    monkeypatch.setattr(server.Friday, "_ask_local", chat)

    ask(env, "tell me about the history of tea")
    assert env.j.asks.current() is not None and env.j.asks.current()["kind"] == "local"
    ask(env, "yes")

    assert env.j.mail_focus is not None


def test_chat_does_not_extend_the_three_minutes(env, box, model, no_model, monkeypatch):
    show_bank(env)
    before = env.j.mail_focus["at"]
    monkeypatch.setattr(server.Friday, "_ask_local",
                        lambda self, text, **kwargs: (local_chat.Turn(reply="A general answer."), None))

    ask(env, "tell me about the history of tea")

    assert env.j.mail_focus["at"] == before


def test_ask_claude_and_its_yes_keep_the_mail_on_screen(env, box, model, no_model, monkeypatch):
    show_bank(env)

    async def answer_ask(self, asked, answer):
        return "Claude says tea is old.", "Claude", None
    monkeypatch.setattr(server.Friday, "_answer_ask", answer_ask)

    ask(env, "ask claude about the history of tea")
    assert env.j.asks.current()["kind"] == "send_claude"
    assert env.j.mail_focus is not None
    ask(env, "yes")

    assert env.j.mail_focus is not None
