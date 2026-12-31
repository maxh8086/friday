"""
The local model picks an action when no fixed phrase matches (intent.py, server.py).

intent.pick is tested with a fake llama-server (no network). The server tests use the env fixture from
test_listening.py and the Google fakes from test_google_server.py; nothing reaches Google or a model.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_intent.py
"""

import asyncio
import json
import sys
import urllib.error
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import intent         # noqa: E402
import conversations  # noqa: E402
import llama          # noqa: E402
import mail           # noqa: E402
import reminders      # noqa: E402
import server         # noqa: E402
import settings       # noqa: E402
import turnlog        # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402
from test_google_server import events, inbox, no_model, ask, friday_lines, views, SENTINEL   # noqa: F401,E402

REAL_PICK = intent.pick          # conftest replaces intent.pick with a "skipped" fake; these tests use the real one
MODEL = settings.DEFAULT_LOCAL_MODEL
NOW = datetime(2026, 12, 29, 14, 5)
TOOL_NAMES = {"show_mail", "show_calendar", "daily_summary", "list_reminders", "explain_mail", "set_reminder",
              "mute_microphone", "lock_private_items", "new_conversation", "learn_voice", "test_my_voice",
              "test_other_voice"}
MISSING = ("What should I remind you, and when? Say it in one sentence, with a time today or tomorrow, "
           "or in minutes or hours.")


@pytest.fixture(autouse=True)
def real_pick(monkeypatch):
    monkeypatch.setattr(intent, "pick", REAL_PICK)
    yield


class FakeLlama:
    """Stands in for llama.call. Answers /v1/models with the given entries and /v1/chat/completions with reply."""

    def __init__(self, models=None, reply=None, error=None, models_error=None):
        self.models = [loaded_entry()] if models is None else models
        self.reply = chat() if reply is None else reply
        self.error = error
        self.models_error = models_error
        self.calls = []

    def __call__(self, path, body=None, timeout=10):
        self.calls.append((path, body, timeout))
        if path == "/v1/models":
            if self.models_error is not None:
                raise self.models_error
            return {"data": self.models}
        if self.error is not None:
            raise self.error
        return self.reply

    def chat_calls(self):
        return [call for call in self.calls if call[0] == "/v1/chat/completions"]


def loaded_entry(**changes):
    entry = {"id": MODEL, "aliases": [MODEL], "status": {"value": "loaded"},
             "architecture": {"input_modalities": ["text"]}}
    entry.update(changes)
    return entry


def chat(name=None, args="{}", content=""):
    calls = [{"id": "c1", "function": {"name": name, "arguments": args}}] if name else []
    return {"choices": [{"message": {"content": content, "tool_calls": calls}}],
            "usage": {"prompt_tokens": 40, "completion_tokens": 3}}


@pytest.fixture
def fake_llama(monkeypatch):
    fake = FakeLlama()
    monkeypatch.setattr(llama, "call", fake)
    return fake


# ---------------------------------------------------------------------------
# pick: each tool, and the replies that count as no action
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text, expected", [
    ("anything new in my inbox", ("show_mail", {"which": "today"})),
    ("anything from linkedin in my inbox", ("show_mail", {"which": "linkedin"})),
])
def test_show_mail_is_picked_with_its_which(fake_llama, text, expected):
    fake_llama.reply = chat("show_mail", json.dumps({"which": expected[1]["which"]}))
    assert intent.pick(text, NOW) == expected


def test_show_calendar_is_picked(fake_llama):
    fake_llama.reply = chat("show_calendar")
    assert intent.pick("what does my day look like", NOW) == ("show_calendar", {})


def test_daily_summary_is_picked(fake_llama):
    fake_llama.reply = chat("daily_summary")
    assert intent.pick("give me my daily briefing", NOW) == ("daily_summary", {})


def test_list_reminders_is_picked(fake_llama):
    fake_llama.reply = chat("list_reminders")
    assert intent.pick("what reminders do i have", NOW) == ("list_reminders", {})


def test_set_reminder_is_picked(fake_llama):
    fake_llama.reply = chat("set_reminder", json.dumps({"what": "chai", "when": "at 6"}))
    assert intent.pick("mujhe 6 baje chai ka yaad dilana", NOW) == ("set_reminder", {"what": "chai", "when": "at 6"})


def test_set_reminder_with_no_usable_strings_gives_empty_strings(fake_llama):
    fake_llama.reply = chat("set_reminder", json.dumps({"what": 5, "when": None}))
    assert intent.pick("remind me at some point", NOW) == ("set_reminder", {"what": "", "when": ""})


def test_a_bad_tool_name_is_none(fake_llama):
    fake_llama.reply = chat("delete_mail", "{}")
    assert intent.pick("delete all my mail", NOW) == ("none", {})


def test_a_bad_which_is_none(fake_llama):
    fake_llama.reply = chat("show_mail", json.dumps({"which": "trash"}))
    assert intent.pick("empty my trash", NOW) == ("none", {})


def test_a_missing_which_is_none(fake_llama):
    fake_llama.reply = chat("show_mail", "{}")
    assert intent.pick("check my mail", NOW) == ("none", {})


def test_no_tool_call_is_none(fake_llama):
    fake_llama.reply = chat(None, content="NONE")
    assert intent.pick("tell me a joke", NOW) == ("none", {})


def test_only_the_first_tool_call_counts(fake_llama):
    fake_llama.reply = {"choices": [{"message": {"content": "", "tool_calls": [
        {"id": "a", "function": {"name": "show_calendar", "arguments": "{}"}},
        {"id": "b", "function": {"name": "show_mail", "arguments": json.dumps({"which": "today"})}}]}}]}
    assert intent.pick("what is on today", NOW) == ("show_calendar", {})


def test_extra_arguments_are_ignored(fake_llama):
    fake_llama.reply = chat("show_calendar", json.dumps({"date": "tomorrow"}))
    assert intent.pick("what is on today", NOW) == ("show_calendar", {})


def test_a_malformed_argument_string_counts_as_no_arguments(fake_llama):
    fake_llama.reply = chat("show_mail", "{not json")
    assert intent.pick("check my mail", NOW) == ("none", {})


# ---------------------------------------------------------------------------
# pick: the skipped cases make no chat call
# ---------------------------------------------------------------------------
def test_text_over_300_characters_is_skipped_without_a_call(fake_llama):
    assert intent.pick("a" * 301, NOW) == ("skipped", {})
    assert fake_llama.calls == []


def test_text_of_300_characters_is_still_asked(fake_llama):
    intent.pick("a" * 300, NOW)
    assert len(fake_llama.chat_calls()) == 1


def test_a_model_that_is_not_loaded_is_skipped_with_no_chat_call(monkeypatch):
    fake = FakeLlama(models=[loaded_entry(status={"value": "unloaded"})])
    monkeypatch.setattr(llama, "call", fake)
    assert intent.pick("anything new in my inbox", NOW) == ("skipped", {})
    assert fake.chat_calls() == []
    assert all(call[0] != "/v1/models/load" and call[0] != "/models/load" for call in fake.calls)


def test_a_model_that_is_missing_is_skipped(monkeypatch):
    fake = FakeLlama(models=[loaded_entry(id="some-other-model", aliases=["some-other-model"])])
    monkeypatch.setattr(llama, "call", fake)
    assert intent.pick("anything new in my inbox", NOW) == ("skipped", {})
    assert fake.chat_calls() == []


def test_a_model_without_tools_is_skipped(monkeypatch):
    fake = FakeLlama()
    monkeypatch.setattr(llama, "call", fake)
    monkeypatch.setattr(llama, "capabilities", lambda entry: ["completion"])
    assert intent.pick("anything new in my inbox", NOW) == ("skipped", {})
    assert fake.chat_calls() == []


def test_a_model_found_by_its_alias_is_used(monkeypatch):
    fake = FakeLlama(models=[loaded_entry(id="x-1", aliases=[MODEL])])
    monkeypatch.setattr(llama, "call", fake)
    fake.reply = chat("show_calendar")
    assert intent.pick("what is on today", NOW) == ("show_calendar", {})


def test_a_chat_error_is_skipped(monkeypatch):
    monkeypatch.setattr(llama, "call", FakeLlama(error=urllib.error.URLError("refused")))
    assert intent.pick("anything new in my inbox", NOW) == ("skipped", {})


def test_a_timeout_is_skipped(monkeypatch):
    monkeypatch.setattr(llama, "call", FakeLlama(error=TimeoutError("took too long")))
    assert intent.pick("anything new in my inbox", NOW) == ("skipped", {})


def test_a_models_error_is_skipped(monkeypatch):
    monkeypatch.setattr(llama, "call", FakeLlama(models_error=urllib.error.URLError("not running")))
    assert intent.pick("anything new in my inbox", NOW) == ("skipped", {})


def test_a_malformed_reply_is_none(monkeypatch):
    monkeypatch.setattr(llama, "call", FakeLlama(reply={"unexpected": True}))
    assert intent.pick("anything new in my inbox", NOW) == ("none", {})


def test_pick_never_raises(monkeypatch):
    monkeypatch.setattr(llama, "call", FakeLlama(error=RuntimeError("anything at all")))
    assert intent.pick("anything new in my inbox", NOW) == ("skipped", {})


# ---------------------------------------------------------------------------
# pick: the request sent to the model
# ---------------------------------------------------------------------------
def test_the_request_is_one_short_call_with_thinking_off(fake_llama):
    intent.pick("anything new in my inbox", NOW)
    [(path, body, timeout)] = fake_llama.chat_calls()
    assert path == "/v1/chat/completions" and timeout == 3
    assert body["model"] == MODEL
    assert body["temperature"] == 0 and body["max_tokens"] == 80 and body["stream"] is False
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert {tool["function"]["name"] for tool in body["tools"]} == TOOL_NAMES


def test_the_request_has_no_history_and_the_words_as_the_user_message(fake_llama):
    intent.pick("anything new in my inbox", NOW)
    [(_, body, _)] = fake_llama.chat_calls()
    assert [message["role"] for message in body["messages"]] == ["system", "user"]
    assert body["messages"][1]["content"] == "anything new in my inbox"


def test_the_system_text_keeps_its_wording_and_gives_the_time(fake_llama):
    intent.pick("anything new in my inbox", NOW)
    [(_, body, _)] = fake_llama.chat_calls()
    system = body["messages"][0]["content"]
    assert system.startswith(
        "You route a voice assistant's requests. If the user asks to see their own mail or calendar, hear their "
        "daily summary, or list their reminders, call the matching tool. If the user asks what a mail from one person "
        "or company says, call explain_mail with that name in English letters. If the user asks to be reminded of "
        "something, call set_reminder. Copy \"what\" from the user's words in the same script. Write \"when\" in "
        "simple English as one of: in N minutes, in N hours, at H, today at H, tomorrow at H; add am or pm only when "
        "the user's words say which. Timers and alarms get no tool. The user may speak English, Hindi or "
        "Hinglish. For anything else, including general questions about email, calendars or reminders, requests "
        "to write, delete or change something, call no tool and reply with the word NONE.")
    assert "29 December 2026" in system and "14:05" in system


def test_the_model_is_never_loaded_or_unloaded(fake_llama):
    intent.pick("anything new in my inbox", NOW)
    assert all("load" not in path for path, _, _ in fake_llama.calls)


def test_pick_defaults_to_now_when_no_time_is_given(fake_llama):
    intent.pick("what is on today")          # no error, and the call is made
    assert len(fake_llama.chat_calls()) == 1


# ---------------------------------------------------------------------------
# Server: the picked action runs as the fixed command does
# ---------------------------------------------------------------------------
def stored_conversation_text():
    """Everything the conversation store holds on disk, as text (the store has its own files from start-up)."""
    root = conversations.DIR
    if not root.exists():
        return ""
    return "\n".join(path.read_text(encoding="utf-8", errors="replace") for path in root.rglob("*") if path.is_file())


def turn_records(folder):
    records = []
    for path in sorted(folder.glob("turns-*.jsonl")):
        records += [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return records


def pick_returns(monkeypatch, tool, args=None):
    calls = []

    def fake(text, now=None):
        calls.append(text)
        return tool, args or {}
    monkeypatch.setattr(intent, "pick", fake)
    return calls


def test_a_picked_mail_request_opens_the_mail_view_and_calls_no_model(env, inbox, no_model, monkeypatch):
    pick_returns(monkeypatch, "show_mail", {"which": "today"})
    env.j.last_question = "earlier question"
    ask(env, "anything new in my inbox")
    [view] = views(env)
    assert view["kind"] == "mail" and view["title"] == "Mail today"
    assert len(friday_lines(env)) == 1
    assert "anything new in my inbox" not in stored_conversation_text()
    assert SENTINEL not in stored_conversation_text()
    assert env.j.last_question == "earlier question"


def test_a_picked_linkedin_request_shows_only_linkedin(env, inbox, no_model, monkeypatch):
    pick_returns(monkeypatch, "show_mail", {"which": "linkedin"})
    ask(env, "anything from linkedin in my inbox")
    [view] = views(env)
    assert [row["linkedin"] for row in view["rows"]] == [True]


def test_a_picked_calendar_request_opens_the_calendar_view(env, events, no_model, monkeypatch):
    pick_returns(monkeypatch, "show_calendar")
    ask(env, "what does my day look like")
    [view] = views(env)
    assert view["kind"] == "calendar" and view["title"] == "Calendar today"


def test_a_picked_summary_is_built_without_a_model(env, inbox, no_model, monkeypatch):
    pick_returns(monkeypatch, "daily_summary")
    ask(env, "give me my daily briefing")
    assert len(friday_lines(env)) == 1 and "couldn't read" not in friday_lines(env)[0]
    assert "give me my daily briefing" not in stored_conversation_text()


def test_a_picked_reminder_list_is_the_fixed_list(env, no_model, monkeypatch):
    reminders.add("call the bank", datetime(2026, 12, 29, 17, 0).timestamp())
    pick_returns(monkeypatch, "list_reminders")
    ask(env, "what reminders do i have")
    assert friday_lines(env) == [reminders.listing()]
    assert "call the bank" in friday_lines(env)[0]


def fake_local_engine(monkeypatch):
    """The Local engine answers with a fixed reply; the words it was given are recorded."""
    seen = []

    def fake_local(self, text, **kwargs):
        seen.append(text)
        return SimpleNamespace(pending=None, reply="A joke.", streamed_chars=None, searches=0, sources=None), None
    monkeypatch.setattr(server.Friday, "_ask_local", fake_local)
    return seen


def test_none_goes_to_the_model_as_today(env, monkeypatch):
    pick_returns(monkeypatch, "none")
    seen = fake_local_engine(monkeypatch)
    ask(env, "tell me a joke")
    assert seen == ["tell me a joke"]


def test_skipped_goes_to_the_model_as_today(env, monkeypatch):
    pick_returns(monkeypatch, "skipped")
    seen = fake_local_engine(monkeypatch)
    ask(env, "tell me a joke")
    assert seen == ["tell me a joke"]


def test_the_setting_off_means_the_picker_is_not_called(env, inbox, no_model, monkeypatch):
    calls = pick_returns(monkeypatch, "show_mail", {"which": "today"})
    monkeypatch.setattr(settings, "understand_wordings", lambda: False)
    ask(env, "anything new in my inbox")
    assert calls == []


def test_a_fixed_command_never_calls_the_picker(env, inbox, no_model, monkeypatch):
    calls = pick_returns(monkeypatch, "show_calendar")
    ask(env, "check my mail")
    assert calls == []
    [view] = views(env)
    assert view["kind"] == "mail"


def test_a_work_computer_gets_the_off_text_and_no_mail_view(env, inbox, no_model, monkeypatch):
    pick_returns(monkeypatch, "show_mail", {"which": "today"})
    monkeypatch.setattr(settings, "is_personal", lambda: False)
    ask(env, "anything new in my inbox")
    assert friday_lines(env) == [settings.off_text("Google")]
    assert views(env) == []


def test_the_turn_record_has_the_tool_code_and_none_of_the_words(env, inbox, no_model, monkeypatch, tmp_path):
    pick_returns(monkeypatch, "show_mail", {"which": "today"})
    ask(env, "anything new in my inbox")
    records = turn_records(turnlog.DIR)
    assert records and records[-1]["tool"] == "show_mail"
    text = json.dumps(records)
    assert "anything new in my inbox" not in text and SENTINEL not in text


def test_the_turn_record_says_skipped_when_the_picker_could_not_answer(env, monkeypatch):
    pick_returns(monkeypatch, "skipped")
    fake_local_engine(monkeypatch)
    ask(env, "tell me a joke")
    assert turn_records(turnlog.DIR)[-1]["tool"] == "skipped"


# ---------------------------------------------------------------------------
# Picked reminders: the picker's set_reminder is asked, and stored only on yes
# ---------------------------------------------------------------------------
def test_a_hinglish_clock_time_is_asked_then_stored(env, no_model, monkeypatch):
    pick_returns(monkeypatch, "set_reminder", {"what": "paani peene", "when": "at 6"})
    ask(env, "mujhe 6 baje paani peene ka yaad dilana")
    assert reminders._load() == [] and "paani peene" in friday_lines(env)[-1]
    ask(env, "haan")
    assert [r["text"] for r in reminders._load()] == ["paani peene"]


def test_an_unmatched_wording_is_asked_too(env, no_model, monkeypatch):
    pick_returns(monkeypatch, "set_reminder", {"what": "call the bank", "when": "at 5"})
    ask(env, "nudge me at 5 to call the bank")
    assert friday_lines(env)[-1].startswith("Set a reminder at ")
    assert friday_lines(env)[-1].endswith(": call the bank. Yes or no?")
    assert reminders._load() == []


def test_an_unmatched_wording_keeps_the_last_question(env, no_model, monkeypatch):
    pick_returns(monkeypatch, "set_reminder", {"what": "call the bank", "when": "in 20 minutes"})
    env.j.last_question = "earlier question"
    ask(env, "nudge me in 20 minutes to call the bank")
    assert env.j.last_question == "earlier question"


def test_an_unmatched_wording_question_is_logged_as_said(env, no_model, monkeypatch):
    pick_returns(monkeypatch, "set_reminder", {"what": "call the bank", "when": "in 20 minutes"})
    logged = []
    monkeypatch.setattr(env.j, "log", lambda *args, **kwargs: logged.append(args))
    ask(env, "nudge me in 20 minutes to call the bank")
    assert logged and logged[-1][1].endswith("Yes or no?")
    assert "Asked before searching the web." not in logged[-1][1]


def test_an_untrustworthy_reply_gets_the_missing_line(env, no_model, monkeypatch):
    pick_returns(monkeypatch, "set_reminder", {"what": "call the bank", "when": "now"})
    ask(env, "remind me to call the bank now")
    assert friday_lines(env)[-1] == MISSING
    assert reminders._load() == []


@pytest.mark.parametrize("outcome", ["none", "skipped"])
def test_without_a_pick_the_refusal_is_as_today(env, no_model, monkeypatch, outcome):
    pick_returns(monkeypatch, outcome)
    ask(env, "remind me to call")
    assert friday_lines(env)[-1].startswith("I couldn't set that.")
    assert reminders._load() == []


def test_setting_off_never_calls_the_picker(env, no_model, monkeypatch):
    calls = pick_returns(monkeypatch, "set_reminder", {"what": "call the bank", "when": "in 20 minutes"})
    monkeypatch.setattr(settings, "understand_wordings", lambda: False)
    ask(env, "remind me to call")
    assert calls == []
    assert friday_lines(env)[-1].startswith("I couldn't set that.")


def test_a_readable_wording_never_calls_the_picker(env, no_model, monkeypatch):
    calls = pick_returns(monkeypatch, "set_reminder", {"what": "call the bank", "when": "in 20 minutes"})
    ask(env, "remind me to call the bank in 20 minutes")
    assert calls == []
    assert friday_lines(env)[-1].endswith(": call the bank. Yes or no?")


def test_the_picked_reminder_turn_records_its_tool_code(env, no_model, monkeypatch):
    pick_returns(monkeypatch, "set_reminder", {"what": "call the bank", "when": "in 20 minutes"})
    ask(env, "nudge me in 20 minutes to call the bank")
    assert turn_records(turnlog.DIR)[-1]["tool"] == "set_reminder"


# ---------------------------------------------------------------------------
# The setting: sent with the others, saved by voice_save, and a checkbox in the HUD (source checks, as elsewhere)
# ---------------------------------------------------------------------------
SERVER = Path(__file__).parent.parent / "server.py"
PAGE = Path(__file__).parent.parent / "hud" / "index.html"


def test_the_setting_is_sent_with_the_other_settings(env):
    assert env.j.settings_message()["understand_wordings"] is True


def test_the_setting_is_saved_by_voice_save():
    text = SERVER.read_text(encoding="utf-8")
    assert '''if msg.get("understand_wordings") is not None:\n                        settings.save_understand_wordings(msg["understand_wordings"])''' in text


def test_the_hud_has_the_understand_wordings_checkbox_next_to_the_daily_summary():
    text = PAGE.read_text(encoding="utf-8")
    assert 'id="set-understand-wordings" type="checkbox"> Understand other wordings' in text
    assert "if (typeof m.understand_wordings === 'boolean') $('set-understand-wordings').checked = m.understand_wordings;" in text
    assert "$('set-understand-wordings').onchange = e => send({ type: 'voice_save', understand_wordings: e.target.checked });" in text
    assert text.index("set-understand-wordings") > text.index("set-daily-summary")


# ---------------------------------------------------------------------------
# The picker chooses four commands (v0.2.105): a new conversation, and the three voice sessions
# ---------------------------------------------------------------------------
NEW_TOOLS = ("new_conversation", "learn_voice", "test_my_voice", "test_other_voice")


@pytest.mark.parametrize("name", NEW_TOOLS)
def test_the_four_commands_are_picked_with_no_arguments(fake_llama, name):
    fake_llama.reply = chat(name)
    assert intent.pick("some words", NOW) == (name, {})


def voice_starts(env, monkeypatch):
    """start_voice_session is replaced: the kind and the language it is started with are recorded."""
    started = []

    async def fake_start(kind, hindi=False):
        started.append((kind, hindi))
    monkeypatch.setattr(env.j, "start_voice_session", fake_start)
    return started


async def _until(predicate, limit=2.0):
    waited = 0.0
    while not predicate() and waited < limit:
        await asyncio.sleep(0.05)
        waited += 0.05


def ask_and_wait(env, text, started):
    """A typed request, then the wait for the voice session the turn schedules after its reply."""
    async def body():
        await asyncio.wait_for(env.j.handle(text, source="typed"), TIMEOUT)
        await _until(lambda: started)
    run(env, body)


@pytest.mark.parametrize("tool, kind", [("learn_voice", "enrol"), ("test_my_voice", "test_owner"),
                                        ("test_other_voice", "test_other")])
def test_a_picked_voice_command_starts_its_session_after_the_turn(env, no_model, monkeypatch, tool, kind):
    pick_returns(monkeypatch, tool)
    started = voice_starts(env, monkeypatch)
    ask_and_wait(env, "I would like Friday to hear my voice now", started)
    assert started == [(kind, False)]
    assert friday_lines(env) == []                      # no reply line: the session speaks its own prompts


def test_a_picked_learn_voice_is_not_offered_again(env, no_model, monkeypatch):
    pick_returns(monkeypatch, "learn_voice")
    started = voice_starts(env, monkeypatch)
    ask_and_wait(env, "I would like Friday to hear my voice now", started)
    assert env.j.enrol_offer_done is True


def test_a_picked_voice_command_on_a_work_computer_goes_to_chat(env, monkeypatch):
    pick_returns(monkeypatch, "learn_voice")
    monkeypatch.setattr(settings, "is_personal", lambda: False)
    started = voice_starts(env, monkeypatch)
    seen = fake_local_engine(monkeypatch)
    ask(env, "I would like Friday to hear my voice now")
    assert started == []
    assert seen == ["I would like Friday to hear my voice now"]


def test_a_picked_new_conversation_starts_one_and_stores_nothing(env, no_model, monkeypatch):
    pick_returns(monkeypatch, "new_conversation")
    conversations.exchange("an earlier question", "An earlier answer.", "instant")
    ends = []
    monkeypatch.setattr(env.j.brain, "end_conversation", lambda: ends.append(1))
    ask(env, "let us have a fresh start for our talk")
    assert ends == [1]
    assert friday_lines(env) == ["Conversation closed. Next time we talk, it starts fresh."]
    assert "fresh start for our talk" not in stored_conversation_text()


def test_the_exact_phrases_work_with_the_picker_off(env, monkeypatch):
    monkeypatch.setattr(settings, "understand_wordings", lambda: False)

    def no_pick(text, now=None, resume=False):
        raise AssertionError("the picker was called")
    monkeypatch.setattr(intent, "pick", no_pick)
    ends = []
    monkeypatch.setattr(env.j.brain, "end_conversation", lambda: ends.append(1))
    ask(env, "close the conversation")
    assert ends == [1]
    assert friday_lines(env) == ["Conversation closed. Next time we talk, it starts fresh."]
