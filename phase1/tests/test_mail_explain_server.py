"""
Explaining one person's mail in the server (v0.2.55, stage 1): the picker's explain_mail turn, the "which one?"
question, cancel, the sentences for none, secret and unavailable, the private turn (nothing stored or logged, no engine),
the explanation spoken and shown only in the mail panel, no follow-up window after an explanation, and "all in this
filter" acting on the one mail only. Fake Gmail, fake local model, fake picker. Made-up names, example.com only.
"""

import asyncio
import base64
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import server          # noqa: E402
import google_auth     # noqa: E402
import intent         # noqa: E402
import llama          # noqa: E402
import mail           # noqa: E402
import mail_actions   # noqa: E402
import mail_habits    # noqa: E402
import mail_explain   # noqa: E402
import hindi          # noqa: E402
import settings       # noqa: E402
from google_fakes import install, connect, json_reply   # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402
from test_google_server import ask, views, friday_lines, no_model, folders, every_file_text, SENTINEL   # noqa: F401,E402


def b64(text):
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii")


# id: (sender, subject, body text, is it unread)
MAILS = {
    "e1": ("Meera Kulkarni <meera@example.com>", "Bill for March",
           f"Your bill is Rs. 500, due on 5 January. Pay it online. {SENTINEL}", True),
    "e2": ("Meera K <meera.k@example.org>", "Health checkup",
           "Your checkup report is ready. Please collect it on Monday.", False),
    "e3": ("Power Co <bills@example.com>", "Your OTP is 482913",
           "Your one-time code is 482913. Do not share it.", True),
}


class Mails:
    """Fake Gmail: sender search, metadata and the full text of each mail."""

    def __init__(self, mails):
        self.mails = mails

    def listing(self, method, url, headers, body):
        from urllib.parse import urlsplit, parse_qs
        q = parse_qs(urlsplit(url).query).get("q", [""])[0]
        name = q.split('"')[1].lower() if '"' in q else ""
        found = [{"id": k} for k, (sender, _, _, _) in self.mails.items() if name and name in sender.lower()]
        return json_reply({"messages": found})

    def item(self, method, url, headers, body):
        mid = url.split("/")[-1].split("?")[0]
        sender, subject, text, unread = self.mails[mid]
        labels = ["INBOX"] + (["UNREAD"] if unread else [])
        if "format=full" in url:
            payload = {"mimeType": "text/plain", "filename": "", "headers": [],
                       "body": {"data": b64(text)}}
            return json_reply({"id": mid, "payload": payload, "labelIds": labels})
        return json_reply({"id": mid, "labelIds": labels, "internalDate": "1767000000000",
                           "payload": {"headers": [{"name": "From", "value": sender},
                                                   {"name": "Subject", "value": subject}]}})


@pytest.fixture
def mails(env, monkeypatch, tmp_path):
    monkeypatch.setattr(mail_actions, "LOG_FILE", tmp_path / "google" / "google_actions.bin")
    monkeypatch.setattr(google_auth, "RETRY_WAITS", (0, 0, 0))
    monkeypatch.setattr(mail_habits, "note_friday", lambda ids, now=None: None)
    monkeypatch.setattr(settings, "understand_wordings", lambda: True)
    monkeypatch.setattr(intent, "model_ready", lambda: True)
    monkeypatch.setattr(intent, "pick", lambda text, now=None: ("skipped", {}))
    fake = install(monkeypatch)
    connect()
    box = Mails(MAILS)
    fake.routes.insert(0, (mail.LIST_URL + "?", box.listing))
    fake.routes.insert(1, (mail.LIST_URL + "/", box.item))
    box.fake = fake
    state = {"speech": [], "model": [], "answer": "Your bill is Rs. 500. It is due on 5 January."}

    def speak(text):                 # the env fixture makes speak_reply an instance attribute: set it on the instance
        state["speech"].append(text)

    def call(path, body=None, timeout=10):
        state["model"].append((path, body))
        return {"choices": [{"message": {"content": state["answer"]}}]}
    env.j.speak_reply = speak
    monkeypatch.setattr(llama, "call", call)
    box.state = state
    return box


def pick_as(monkeypatch, sender):
    monkeypatch.setattr(intent, "pick", lambda text, now=None: ("explain_mail", {"sender": sender}))


def last_view(env):
    return views(env)[-1]


def fetched_bodies(box):
    return [url for _, url, _, _ in box.fake.calls if "format=full" in url]


def test_one_sender_is_explained_on_the_screen_and_spoken_not_written(env, mails, monkeypatch, no_model):
    pick_as(monkeypatch, "Meera Kulkarni")
    ask(env, "explain Meera Kulkarni's mail")
    view = last_view(env)
    assert view["kind"] == "mail" and view["filter"] == "explain"
    assert [r["main"] for r in view["rows"]] == ["Bill for March"]
    assert view["explain"]["sender"] == "Meera Kulkarni"
    assert view["explain"]["explanation"] == "Your bill is Rs. 500. It is due on 5 January."
    assert SENTINEL in view["explain"]["text"]
    assert friday_lines(env)[-1] == "The explanation is on the screen."
    assert mails.state["speech"][-1] == "Your bill is Rs. 500. It is due on 5 January."
    assert SENTINEL not in json.dumps([m for m in env.sent if m.get("type") == "transcript"])
    assert all(SENTINEL not in line for line in friday_lines(env))
    assert all(SENTINEL not in h["text"] for h in env.j.history if "text" in h)


def test_the_mail_text_is_sent_to_the_local_model_once_and_nowhere_else(env, mails, monkeypatch, folders, no_model):
    pick_as(monkeypatch, "Meera Kulkarni")
    ask(env, "explain Meera Kulkarni's mail")
    assert len(mails.state["model"]) == 1
    path, body = mails.state["model"][0]
    assert "tools" not in body and "max_tokens" not in body
    for path_, text in every_file_text(folders, "google"):
        assert SENTINEL not in text, path_
    assert not server.LOG_FILE.exists() or SENTINEL not in server.LOG_FILE.read_text(encoding="utf-8")


def test_several_senders_ask_which_one_and_a_number_picks(env, mails, monkeypatch, no_model):
    pick_as(monkeypatch, "Meera")
    ask(env, "explain Meera's mail")
    assert friday_lines(env)[-1] == "I found 2: Meera Kulkarni and Meera K. Which one?"
    assert not fetched_bodies(mails)            # no body is read before one is chosen
    ask(env, "two")
    assert "format=full" in fetched_bodies(mails)[-1] and "meera.k" not in fetched_bodies(mails)[-1]
    assert friday_lines(env)[-1] == "The explanation is on the screen."


def test_a_name_picks_and_cancel_drops_the_question(env, mails, monkeypatch, no_model):
    pick_as(monkeypatch, "Meera")
    ask(env, "explain Meera's mail")
    ask(env, "cancel")
    assert friday_lines(env)[-1] == "Okay."
    assert not fetched_bodies(mails)
    ask(env, "explain Meera's mail")
    ask(env, "Meera K")
    assert friday_lines(env)[-1] == "The explanation is on the screen."


def test_no_mail_from_that_name_says_so(env, mails, monkeypatch, no_model):
    pick_as(monkeypatch, "Nobody Here")
    ask(env, "explain Nobody Here's mail")
    assert friday_lines(env)[-1] == "I found no mail from that name in the last 90 days."
    assert mails.state["model"] == []


def test_a_sign_in_code_mail_is_shown_only_and_makes_no_model_call(env, mails, monkeypatch, no_model):
    pick_as(monkeypatch, "Power Co")
    ask(env, "explain Power Co's mail")
    assert friday_lines(env)[-1] == ("This looks like a sign-in code or password mail, "
                                     "so I've only put it on the screen.")
    assert mails.state["model"] == []
    assert last_view(env)["explain"]["explanation"] == ""
    assert "482913" not in json.dumps([m for m in env.sent if m.get("type") == "transcript"])


def test_a_failed_explanation_says_so_and_keeps_the_mail_on_screen(env, mails, monkeypatch, no_model):
    pick_as(monkeypatch, "Meera Kulkarni")
    mails.state["answer"] = ""
    ask(env, "explain Meera Kulkarni's mail")
    assert friday_lines(env)[-1] == "I couldn't explain it; it is on the screen."
    assert last_view(env)["explain"]["explanation"] == ""
    assert SENTINEL in last_view(env)["explain"]["text"]


def test_the_model_being_unavailable_reads_no_mail(env, mails, monkeypatch, no_model):
    pick_as(monkeypatch, "Meera Kulkarni")
    monkeypatch.setattr(intent, "model_ready", lambda: False)
    ask(env, "explain Meera Kulkarni's mail")
    assert friday_lines(env)[-1] == "I can't explain mail right now."
    assert not fetched_bodies(mails)


def test_a_mail_request_with_the_picker_unable_to_run_goes_to_no_engine(env, mails, monkeypatch, no_model):
    monkeypatch.setattr(intent, "pick", lambda text, now=None: ("skipped", {}))
    ask(env, "Meera Kulkarni's mail")
    assert friday_lines(env)[-1] == "I can't explain mail right now."
    assert mails.state["model"] == [] and not fetched_bodies(mails)


def test_hindi_asks_get_hindi_sentences(env, mails, monkeypatch, no_model):
    pick_as(monkeypatch, "Nobody Here")
    ask(env, "नोबडी हियर का ईमेल समझाओ")
    assert friday_lines(env)[-1] == hindi.plain_stops("पिछले 90 दिनों में उस नाम से कोई मेल नहीं मिला।")   # the transcript shows the stops plainly


def test_an_explanation_does_not_open_the_follow_up_window(env, mails, monkeypatch, no_model):
    opened = []

    async def record(self):
        opened.append(True)
    monkeypatch.setattr(server.Friday, "_open_follow_up", record)
    monkeypatch.setattr(settings, "follow_up", lambda: True)
    pick_as(monkeypatch, "Meera Kulkarni")
    run(env, lambda: asyncio.wait_for(env.j.handle("explain Meera Kulkarni's mail", source="voice"), TIMEOUT))
    assert opened == []


def test_which_one_does_open_the_follow_up_window(env, mails, monkeypatch, no_model):
    opened = []

    async def record(self):
        opened.append(True)
    monkeypatch.setattr(server.Friday, "_open_follow_up", record)
    monkeypatch.setattr(settings, "follow_up", lambda: True)
    pick_as(monkeypatch, "Meera")
    run(env, lambda: asyncio.wait_for(env.j.handle("explain Meera's mail", source="voice"), TIMEOUT))
    assert opened == [True]


def test_all_in_this_filter_acts_on_the_one_mail_only(env, mails, monkeypatch, no_model):
    pick_as(monkeypatch, "Meera Kulkarni")
    ask(env, "explain Meera Kulkarni's mail")
    view_id = last_view(env)["view"]
    run(env, lambda: asyncio.wait_for(
        env.j.mail_message({"type": "google_action", "view": view_id, "action": "trash", "all": True}), TIMEOUT))
    confirm = [m for m in env.sent if m.get("type") == "google_confirm"][-1]
    assert confirm["count"] == 1
    assert [c for c in mails.fake.posts() if c[1] != google_auth.TOKEN_URL] == []   # no Gmail change


def test_the_hud_shows_the_explanation_with_text_only_and_the_note_is_updated():
    hud = (Path(__file__).parent.parent / "hud" / "index.html").read_text(encoding="utf-8")
    start = hud.index("function renderGoogle(m) {")
    end = hud.index("/* ---------- the mail first look", start)
    block = hud[start:end]
    assert "innerHTML" not in block
    assert "google-explain" in block and "explain" in block
    assert "and the text of one mail when you ask to have it explained. Nothing from that text is saved." in hud
