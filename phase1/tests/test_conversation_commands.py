"""
Voice and typed conversation commands, the numbered choice, and the Transcript read from the store.

Fakes and temporary folders only: conftest points conversations.DIR at tmp_path, and the request log is
redirected here. No test starts the real server, the SDK or a model.
"""

import json
from datetime import datetime

import conversations
import server


def _bare_friday():
    """A Friday object without its models: the conversation commands use only self.pick."""
    friday = server.Friday.__new__(server.Friday)
    friday.pick = None
    return friday


def _log(tmp_path, monkeypatch, rows):
    log = tmp_path / "log.jsonl"
    log.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    monkeypatch.setattr(server, "LOG_FILE", log)
    return log


def _say(text, now=None):
    return conversations.append({"role": "user", "text": text, "engine": "claude", "model": "haiku"}, now=now)


# ----- the commands are whole requests ------------------------------------------------------------

def test_list_resume_and_archive_match_the_whole_request():
    assert conversations.parse_command("list conversations") == ("list", "")
    assert conversations.parse_command("Please show my conversations.") == ("list", "")
    assert conversations.parse_command("resume the last conversation") == ("resume_last", "")
    assert conversations.parse_command("resume the hindi chat") == ("resume", "hindi chat")
    assert conversations.parse_command("archive this conversation") == ("archive", "")


def test_a_sentence_that_only_mentions_a_command_is_not_a_command():
    assert conversations.parse_command("tell me how to list conversations in a database") is None
    assert conversations.parse_command("resume") is None
    assert conversations.parse_command("close the conversation") is None   # close has its own path in the server


def test_a_number_picks_from_the_read_out_list_and_nothing_else_does():
    assert conversations.parse_choice("two") == 1
    assert conversations.parse_choice("Number 2") == 1
    assert conversations.parse_choice("second") == 1
    assert conversations.parse_choice("2") == 1
    assert conversations.parse_choice("one") == 0
    assert conversations.parse_choice("0") is None
    assert conversations.parse_choice("two please") is None
    assert conversations.parse_choice("okay") is None


# ----- the store behind the commands --------------------------------------------------------------

def test_find_matches_active_and_archived_titles_and_an_empty_search_finds_nothing():
    first = _say("Plan the Hindi test")
    conversations.archive(first["id"])
    assert [row["id"] for row in conversations.find("hindi")] == [first["id"]]
    assert conversations.find("") == []


def test_archiving_the_current_conversation_clears_it_and_opening_it_brings_it_back():
    conv = _say("plan the hindi test")
    assert conversations.archive(conv["id"]) is True
    assert conversations.current()["id"] != conv["id"]          # the next request starts a new one
    assert conversations.open_conversation(conv["id"])["archived_at"] is None
    assert conversations.current()["id"] == conv["id"]


# ----- the commands in the server --------------------------------------------------------------------

def test_list_then_a_number_opens_that_conversation(tmp_path, monkeypatch):
    _log(tmp_path, monkeypatch, [])
    older = _say("older chat", now=100.0)
    conversations.create(now=150.0)                             # the first one has turns, so a new one starts
    _say("newer chat", now=200.0)
    friday = _bare_friday()
    reply, reload_view = friday._conversation_command("list", "")
    assert reload_view is False
    assert reply.startswith("Your conversations. 1, older chat.")   # the open one (newer chat) is not offered
    assert friday._take_pick("one") == ("open", older["id"])
    assert friday._take_pick("one") is None                      # a pick is answered once


def test_resume_with_more_than_one_match_asks_which_one(tmp_path, monkeypatch):
    _log(tmp_path, monkeypatch, [])
    _say("hindi sentences one", now=100.0)
    conversations.create(now=150.0)
    _say("hindi sentences two", now=200.0)
    friday = _bare_friday()
    reply, reload_view = friday._conversation_command("resume", "hindi")
    assert reload_view is False and "Which one?" in reply
    assert friday._take_pick("1") is not None                    # the pick is open, so a number answers it


def test_resume_with_one_match_switches_and_asks_for_the_transcript_to_reload(tmp_path, monkeypatch):
    _log(tmp_path, monkeypatch, [])
    target = _say("voice lock notes", now=100.0)
    conversations.create(now=150.0)
    friday = _bare_friday()
    reply, reload_view = friday._conversation_command("resume", "voice lock")
    assert reload_view is True and reply == "Resumed voice lock notes."
    assert conversations.current()["id"] == target["id"]


def test_archive_command_clears_the_current_conversation_and_reloads(tmp_path, monkeypatch):
    _log(tmp_path, monkeypatch, [])
    conv = _say("a chat to archive")
    friday = _bare_friday()
    reply, reload_view = friday._conversation_command("archive", "")
    assert reload_view is True and "Archived" in reply
    assert conversations.current()["id"] != conv["id"]


# ----- what the Transcript shows ----------------------------------------------------------------------

def test_turn_lines_keep_known_times_and_recover_imported_ones_from_the_request_log(tmp_path, monkeypatch):
    _log(tmp_path, monkeypatch, [{"ts": "2026-12-27T20:59:44", "you": "what time is it", "friday": "It is 9 pm."}])
    turns = [
        {"role": "user", "text": "what time is it", "engine": "", "model": "", "ts": None},
        {"role": "assistant", "text": "It is 9 pm.", "engine": "claude", "model": "haiku", "ts": None},
        {"role": "user", "text": "an old line not in the log", "engine": "", "model": "", "ts": None},
        {"role": "assistant", "text": "a reply made now", "engine": "instant", "model": "instant", "ts": 1800000000.0},
    ]
    lines = server.turn_lines(turns)
    expected = datetime(2026, 12, 27, 20, 59, 44).timestamp()
    assert lines[0] == {"who": "you", "text": "what time is it", "ts": expected}
    assert lines[1]["ts"] == expected and lines[1]["model"] == "Claude Haiku"
    assert lines[2]["ts"] is None                                # no match: no time is made up
    assert lines[3]["ts"] == 1800000000.0 and lines[3]["model"] == "instant"


def test_a_missing_request_log_gives_no_time(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "LOG_FILE", tmp_path / "missing.jsonl")
    assert server.turn_lines([{"role": "user", "text": "hi", "ts": None}])[0]["ts"] is None


def test_conversation_message_reads_the_current_conversation_from_the_store(tmp_path, monkeypatch):
    _log(tmp_path, monkeypatch, [])
    _say("first words")
    conversations.append({"role": "assistant", "text": "reply", "engine": "claude", "model": "haiku"})
    message = server.conversation_message()
    assert message["type"] == "conversation" and message["title"] == "first words"
    assert [line["who"] for line in message["lines"]] == ["you", "friday"]
    assert message["lines"][1]["model"] == "Claude Haiku"
    assert all(isinstance(line["ts"], float) for line in message["lines"])


def test_conversations_message_gives_the_deletion_date_of_archived_ones(tmp_path, monkeypatch):
    _log(tmp_path, monkeypatch, [])
    conv = _say("old chat")
    conversations.archive(conv["id"], now=1000.0)
    message = server.conversations_message()
    assert message["archived"][0]["id"] == conv["id"]
    assert message["archived"][0]["delete_at"] == 1000.0 + conversations.DELETE_AFTER
    assert message["current"] != conv["id"]                      # archiving cleared the pointer


# ----- resume last and list never offer the open conversation -----------------------------------------

def test_resume_last_skips_the_open_conversation_and_empty_ones(tmp_path, monkeypatch):
    _log(tmp_path, monkeypatch, [])
    first = _say("first chat", now=100.0)
    conversations.create(now=150.0)                              # a new one, then its first request
    _say("second chat", now=200.0)
    friday = _bare_friday()
    reply, reload_view = friday._conversation_command("resume_last", "")
    # the open one is second chat: resume last goes to first chat, it does not stay where it is
    assert reply == "Resumed first chat." and reload_view is True
    assert conversations.current()["id"] == first["id"]


def test_resume_last_right_after_new_conversation_goes_to_the_previous_one(tmp_path, monkeypatch):
    _log(tmp_path, monkeypatch, [])
    _say("first chat", now=100.0)
    conversations.create(now=150.0)
    second = _say("second chat", now=200.0)
    conversations.create(now=300.0)                              # 'new conversation': empty and current
    friday = _bare_friday()
    reply, reload_view = friday._conversation_command("resume_last", "")
    assert reply == "Resumed second chat." and reload_view is True
    assert conversations.current()["id"] == second["id"]


def test_resume_last_with_only_the_open_empty_conversation_says_there_is_none(tmp_path, monkeypatch):
    _log(tmp_path, monkeypatch, [])
    conversations.create(now=100.0)
    friday = _bare_friday()
    reply, reload_view = friday._conversation_command("resume_last", "")
    assert reply == "There is no earlier conversation to resume." and reload_view is False


def test_list_after_new_conversation_does_not_read_out_the_empty_current_one(tmp_path, monkeypatch):
    _log(tmp_path, monkeypatch, [])
    _say("only chat", now=100.0)
    conversations.create(now=200.0)                              # empty and current
    friday = _bare_friday()
    reply, _ = friday._conversation_command("list", "")
    assert reply.startswith("Your conversations. 1, only chat.")
    assert "New conversation" not in reply and "2," not in reply


def test_list_with_only_the_open_conversation_says_there_are_no_others(tmp_path, monkeypatch):
    _log(tmp_path, monkeypatch, [])
    _say("the only chat", now=100.0)                             # the open one: nothing else exists
    friday = _bare_friday()
    reply, _ = friday._conversation_command("list", "")
    assert reply == "There are no other conversations yet."


# ----- imported turns: times come from the newest matching request-log row ----------------------------

def test_the_same_text_logged_twice_gives_each_turn_its_own_time(tmp_path, monkeypatch):
    _log(tmp_path, monkeypatch, [
        {"ts": "2026-12-20T08:00:00", "you": "what time is it", "friday": "It is 8 am."},
        {"ts": "2026-12-27T20:59:44", "you": "what time is it", "friday": "It is 9 pm."},
    ])
    turns = [
        {"role": "user", "text": "what time is it", "engine": "", "model": "", "ts": None},
        {"role": "assistant", "text": "It is 8 am.", "engine": "claude", "model": "haiku", "ts": None},
        {"role": "user", "text": "what time is it", "engine": "", "model": "", "ts": None},
        {"role": "assistant", "text": "It is 9 pm.", "engine": "claude", "model": "haiku", "ts": None},
    ]
    early = datetime(2026, 12, 20, 8, 0, 0).timestamp()
    late = datetime(2026, 12, 27, 20, 59, 44).timestamp()
    times = [line["ts"] for line in server.turn_lines(turns)]
    assert times == [early, early, late, late]
