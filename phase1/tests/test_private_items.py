"""Private items: stored turns marked private never reach an engine, and the Transcript shows them locked
while the gate is closed. Made-up names only."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import brain          # noqa: E402
import conversations  # noqa: E402
import local_chat     # noqa: E402
import private_items  # noqa: E402
import server         # noqa: E402

SECRET = "zebra-ledger-7731"


def _seed():
    conversations.create()
    conversations.append({"role": "user", "text": "hello there"})
    conversations.append({"role": "assistant", "text": "hi", "engine": "claude"})
    conversations.append({"role": "assistant", "text": f"Stored {SECRET}", "engine": "instant", "private": True})
    return conversations.current()


def test_append_keeps_the_private_mark_and_the_title_never_comes_from_it():
    conversations.create()
    conversations.append({"role": "assistant", "text": f"Private {SECRET}", "private": True})
    conv = conversations.current()
    assert conv["turns"][-1]["private"] is True
    assert not conv.get("title")                       # a private turn never names the conversation
    conversations.append({"role": "user", "text": "plain question"})
    assert conversations.current()["title"] == "plain question"


def test_a_public_turn_has_no_private_mark():
    conversations.create()
    conversations.append({"role": "user", "text": "hi"})
    assert "private" not in conversations.current()["turns"][-1]


def test_visible_hides_private_turns_while_locked_and_shows_them_unlocked():
    conv = _seed()
    locked = conversations.visible(conv["turns"], unlocked=False)
    assert all(not t.get("private") for t in locked)
    assert len(locked) == 2
    assert len(conversations.visible(conv["turns"], unlocked=True)) == 3


def test_catch_up_never_sends_a_private_turn_to_an_engine():
    conv = _seed()
    block = brain.catch_up(conv["turns"], 0)
    assert "hello there" in block
    assert SECRET not in block


def test_catch_up_keeps_the_seen_count_on_the_full_list():
    conv = _seed()
    # the Claude session has seen the first two turns: only the private one is unseen, so nothing is sent
    assert brain.catch_up(conv["turns"], 2) == ""
    assert brain.catch_up(conv["turns"], 1) and SECRET not in brain.catch_up(conv["turns"], 1)


def test_local_history_leaves_private_turns_out_unless_unlocked():
    conv = _seed()
    locked = local_chat._messages(conv)
    assert all(SECRET not in m["content"] for m in locked)
    open_ = local_chat._messages(conv, unlocked=True)
    assert any(SECRET in m["content"] for m in open_)


def test_transcript_shows_a_locked_placeholder_with_no_other_data():
    conv = _seed()
    lines = server.turn_lines(conv["turns"], unlocked=False)
    locked = [line for line in lines if line.get("locked")]
    assert len(locked) == 1
    assert locked[0]["who"] == "friday"
    assert locked[0]["text"] == "Private item (locked)"
    assert set(locked[0]) == {"who", "text", "ts", "locked"}
    assert all(SECRET not in str(line) for line in lines)


def test_transcript_shows_the_private_text_when_unlocked():
    conv = _seed()
    lines = server.turn_lines(conv["turns"], unlocked=True)
    assert any(SECRET in line["text"] for line in lines)
    assert not any(line.get("locked") for line in lines)


def test_phrases_are_matched_on_the_whole_sentence_only():
    assert private_items.phrase("unlock private items") == "unlock"
    assert private_items.phrase("Unlock private items.") == "unlock"
    assert private_items.phrase("  Show private items ") == "unlock"
    assert private_items.phrase("प्राइवेट खोलो") == "unlock"
    assert private_items.phrase("निजी जानकारी दिखाओ") == "unlock"
    assert private_items.phrase("private kholo") == "unlock"
    assert private_items.phrase("lock private items") == "lock"
    assert private_items.phrase("प्राइवेट बंद करो") == "lock"
    assert private_items.phrase("what do you know about private items") is None
    assert private_items.phrase("please unlock private items and tell me my bank") is None
    assert private_items.phrase("") is None


def test_replies_for_each_result_in_english_and_hindi():
    assert private_items.reply("unlock", "verified") == "Private items are unlocked for 5 minutes."
    assert private_items.reply("unlock", "cancelled") == "Private items stay locked."
    assert private_items.reply("unlock", "unavailable") == (
        "Windows Hello isn't available, so private items stay hidden.")
    assert private_items.reply("lock", "locked") == "Private items are locked."
    assert private_items.reply("unlock", "verified", hindi=True) == "निजी जानकारी 5 मिनट के लिए खुली है।"
    assert private_items.reply("unlock", "cancelled", hindi=True) == "निजी जानकारी बंद ही रहेगी।"
    assert private_items.reply("unlock", "unavailable", hindi=True) == (
        "Windows Hello उपलब्ध नहीं है, इसलिए निजी जानकारी बंद रहेगी।")
    assert private_items.reply("lock", "locked", hindi=True) == "निजी जानकारी बंद कर दी है।"


def _bare_friday(monkeypatch, verdict="verified"):
    """A Friday with only what private_turn needs: the lines are recorded, the Hello check is a fake."""
    import asyncio
    lines = []
    friday = server.Friday.__new__(server.Friday)

    async def say_line(who, text, **_):
        lines.append((who, text))
    friday.say_line = say_line
    friday.loop = None
    monkeypatch.setattr(private_items.GATE, "_verifier", lambda message: verdict)
    monkeypatch.setattr(private_items.GATE, "_until", 0.0)
    monkeypatch.setattr(private_items.GATE, "_last", False)
    monkeypatch.setattr(private_items.GATE, "_screen_locked", lambda: False)
    monkeypatch.setattr(private_items.GATE, "on_change", None)     # an earlier test's Friday must not hear this gate
    return friday, lines, asyncio


def test_unlock_phrase_replies_and_stores_nothing(monkeypatch):
    friday, lines, asyncio = _bare_friday(monkeypatch, verdict="cancelled")
    conversations.create()
    before = len(conversations.current()["turns"])
    asyncio.run(friday.private_turn("unlock", "unlock private items"))
    assert lines == [("you", "unlock private items"), ("friday", "Private items stay locked.")]
    assert len(conversations.current()["turns"]) == before          # not stored


def test_verified_unlock_opens_the_gate_and_lock_closes_it(monkeypatch):
    friday, lines, asyncio = _bare_friday(monkeypatch, verdict="verified")
    asyncio.run(friday.private_turn("unlock"))
    assert private_items.GATE.unlocked() is True
    assert lines[-1] == ("friday", "Private items are unlocked for 5 minutes.")
    asyncio.run(friday.private_turn("lock"))
    assert private_items.GATE.unlocked() is False
    assert lines[-1] == ("friday", "Private items are locked.")


def test_gate_change_with_no_event_loop_does_nothing(monkeypatch):
    friday, _, _ = _bare_friday(monkeypatch)
    friday._private_changed(True)                 # no loop yet: nothing is sent, nothing raises


def test_unlock_word_orders_and_hindi_forms_are_accepted():
    for text in ["private item open karo", "private item open करो", "open private items", "unlock private item",
                 "private खोलो", "Open private items.", "private items unlock karo"]:
        assert private_items.phrase(text) == "unlock", text


def test_unlock_forms_still_need_the_whole_sentence():
    assert private_items.phrase("open private items and read mail") is None
    assert private_items.phrase("unlock private site") is None
    assert private_items.phrase("open private") is None
