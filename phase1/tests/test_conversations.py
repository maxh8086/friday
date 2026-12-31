"""
Shared conversation store (conversations.py). Fake clock, fake Claude delete, temporary folders only:
conftest points conversations.DIR at tmp_path, so no test touches phase1\\data.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_conversations.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import conversations as conv  # noqa: E402

DAY = 24 * 3600
T0 = 1_800_000_000.0


def user(text, now=T0):
    return conv.append({"role": "user", "text": text, "engine": "claude", "model": "haiku"}, now=now)


def files(tmp_path):
    folder = tmp_path / "conversations"
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def test_first_request_becomes_the_title_cut_to_60_characters(tmp_path):
    c = user("  what   is the weather in " + "x" * 80 + " tomorrow ")
    assert len(c["title"]) <= 60
    assert c["title"].startswith("what is the weather in")
    assert c["turns"][0]["text"].startswith("  what")          # the stored text is kept as said


def test_current_is_reused_until_a_new_one_is_created(tmp_path):
    first = conv.current(now=T0)
    assert conv.current(now=T0 + 5)["id"] == first["id"]
    user("hello", now=T0 + 5)                                    # a conversation with turns is not reused by create
    second = conv.create(now=T0 + 6)
    assert conv.current()["id"] == second["id"] != first["id"]


def test_writes_leave_no_temporary_file(tmp_path):
    user("hello")
    assert all(not name.endswith(".tmp") for name in files(tmp_path))
    assert "current" in files(tmp_path)


def test_list_shows_active_most_recent_first_and_archived_separately(tmp_path):
    a = conv.create(now=T0)
    user("old one", now=T0 + 1)
    b = conv.create(now=T0 + 10)
    user("new one", now=T0 + 20)
    conv.archive(a["id"], now=T0 + 30)
    active = [row["id"] for row in conv.list_conversations()]
    assert active == [b["id"]]
    archived = conv.list_conversations(archived=True)
    assert [row["id"] for row in archived] == [a["id"]]
    assert archived[0]["archived_at"] == T0 + 30


def test_find_matches_every_word_in_the_title_without_case(tmp_path):
    user("Plan the Solar Battery budget", now=T0)
    conv.create(now=T0 + 1)
    user("Weather in Pune", now=T0 + 2)
    assert [r["title"] for r in conv.find("solar budget")] == ["Plan the Solar Battery budget"]
    assert [r["title"] for r in conv.find("PUNE")] == ["Weather in Pune"]
    assert conv.find("") == []
    assert conv.find("nothing here") == []


def test_open_reactivates_an_archived_conversation_and_makes_it_current(tmp_path):
    old = user("keep this", now=T0)
    conv.create(now=T0 + 1)
    conv.archive(old["id"], now=T0 + 2)
    reopened = conv.open_conversation(old["id"], now=T0 + 100)
    assert reopened["archived_at"] is None
    assert reopened["last_used"] == T0 + 100
    assert conv.current()["id"] == old["id"]
    assert conv.list_conversations(archived=True) == []


def test_archiving_the_current_one_makes_the_next_request_start_a_new_one(tmp_path):
    c = user("bye", now=T0)
    assert conv.archive(c["id"], now=T0 + 1) is True
    assert conv.current(now=T0 + 2)["id"] != c["id"]
    assert conv.archive("missing-id") is False


def test_unsafe_ids_never_reach_the_file_system(tmp_path):
    assert conv.open_conversation("../../secret") is None
    assert conv.archive("..\\x") is False


def test_sweep_archives_after_three_idle_days_but_never_the_current_one(tmp_path):
    idle = user("idle", now=T0)                                  # idle for more than 3 days by T0+4 days
    current = conv.create(now=T0 + 2 * DAY)                      # current, also idle for 2 days only
    counts = conv.sweep(now=T0 + 4 * DAY)
    assert counts["archived"] == 1
    assert [r["id"] for r in conv.list_conversations(archived=True)] == [idle["id"]]
    assert conv.current()["id"] == current["id"]
    assert conv.list_conversations()[0]["id"] == current["id"]


def test_sweep_keeps_a_conversation_used_within_three_days(tmp_path):
    c = user("fresh", now=T0)
    conv.create(now=T0 + DAY)
    assert conv.sweep(now=T0 + 2 * DAY)["archived"] == 0
    assert c["id"] in [r["id"] for r in conv.list_conversations()]


def test_sweep_deletes_seven_days_after_archiving_and_calls_claude_delete_first(tmp_path):
    c = user("gone soon", now=T0)
    c_file = conv._path(c["id"])
    data = json.loads(c_file.read_text(encoding="utf-8"))
    data["claude_session"] = "sess-1"
    c_file.write_text(json.dumps(data), encoding="utf-8")
    conv.archive(c["id"], now=T0 + DAY)
    conv.create(now=T0 + DAY)
    deleted = []
    assert conv.sweep(now=T0 + 8 * DAY - 1, delete_claude=deleted.append)["deleted"] == 0
    counts = conv.sweep(now=T0 + 9 * DAY, delete_claude=deleted.append)
    assert counts["deleted"] == 1
    assert deleted == ["sess-1"]
    assert not c_file.exists()


def test_a_failed_claude_delete_keeps_the_file_for_the_next_sweep(tmp_path):
    c = user("retry me", now=T0)
    c_file = conv._path(c["id"])
    data = json.loads(c_file.read_text(encoding="utf-8"))
    data["claude_session"] = "sess-2"
    c_file.write_text(json.dumps(data), encoding="utf-8")
    conv.archive(c["id"], now=T0)
    conv.create(now=T0)

    def broken(session):
        raise RuntimeError("cli busy")

    assert conv.sweep(now=T0 + 10 * DAY, delete_claude=broken)["kept"] == 1
    assert c_file.exists()
    assert conv.sweep(now=T0 + 11 * DAY, delete_claude=lambda s: None)["deleted"] == 1


def test_sweep_never_deletes_what_it_cannot_read_or_date(tmp_path):
    folder = tmp_path / "conversations"
    folder.mkdir(parents=True)
    (folder / "broken.json").write_text("{not json", encoding="utf-8")
    (folder / "nodate.json").write_text(json.dumps(
        {"id": "nodate", "title": "x", "turns": []}), encoding="utf-8")
    (folder / "noarch.json").write_text(json.dumps(
        {"id": "noarch", "title": "x", "turns": [], "archived_at": None}), encoding="utf-8")
    (folder / "badarch.json").write_text(json.dumps(
        {"id": "badarch", "title": "x", "turns": [], "archived_at": "yesterday"}), encoding="utf-8")
    counts = conv.sweep(now=T0 + 100 * DAY)
    assert counts == {"archived": 0, "deleted": 0, "kept": 0}
    assert sorted(p.name for p in folder.iterdir()) == [
        "badarch.json", "broken.json", "noarch.json", "nodate.json"]


def test_sweep_skips_a_file_whose_recorded_id_differs_from_its_name(tmp_path):
    folder = tmp_path / "conversations"
    folder.mkdir(parents=True)
    (folder / "other.json").write_text(json.dumps(
        {"id": "real", "last_used": T0, "archived_at": T0, "turns": []}), encoding="utf-8")
    assert conv.sweep(now=T0 + 100 * DAY)["deleted"] == 0
    assert (folder / "other.json").exists()


def fake_local_history(tmp_path, items):
    path = tmp_path / "local_history.json"
    path.write_text(json.dumps(items), encoding="utf-8")
    return path


def test_first_start_imports_claude_as_current_and_local_once(tmp_path):
    local = fake_local_history(tmp_path, [{"role": "user", "content": "hi local"},
                                          {"role": "assistant", "content": "hello"}])
    claude = [{"role": "user", "text": "earlier claude"}, {"role": "assistant", "text": "ok"}]
    assert conv.import_first_start("sess-9", claude, local, now=T0) is True
    current = conv.current()
    assert current["claude_session"] == "sess-9"
    assert current["claude_seen"] == 2 == len(current["turns"])
    assert current["title"] == "earlier claude"
    titles = sorted(r["title"] for r in conv.list_conversations())
    assert titles == ["earlier claude", "hi local"]
    assert conv.import_first_start("sess-9", claude, local, now=T0 + 1) is False   # marker stops it


def test_first_start_with_unreadable_claude_transcript_writes_nothing(tmp_path):
    local = fake_local_history(tmp_path, [{"role": "user", "content": "hi"}])
    assert conv.import_first_start("sess-9", None, local, now=T0) is False
    assert conv.list_conversations() == []
    assert not (tmp_path / "conversations" / conv.MARKER).exists()


def test_first_start_with_broken_local_history_keeps_the_old_file_and_retries(tmp_path):
    bad = tmp_path / "local_history.json"
    bad.write_text("{oops", encoding="utf-8")
    assert conv.import_first_start(None, None, bad, now=T0) is False
    assert bad.read_text(encoding="utf-8") == "{oops"
    bad.write_text(json.dumps([{"role": "user", "content": "now fine"}]), encoding="utf-8")
    assert conv.import_first_start(None, None, bad, now=T0) is True


def test_first_start_with_no_history_at_all_still_marks_done(tmp_path):
    assert conv.import_first_start(None, None, tmp_path / "missing.json", now=T0) is True
    assert conv.list_conversations() == []


def test_local_only_import_makes_the_local_history_current(tmp_path):
    local = fake_local_history(tmp_path, [{"role": "user", "content": "hi local"},
                                          {"role": "assistant", "content": "hello"}])
    assert conv.import_first_start(None, None, local, now=T0) is True
    assert conv.current()["title"] == "hi local"              # no empty conversation replaces it
    assert len(conv.current()["turns"]) == 2


def test_create_reuses_an_empty_current_conversation(tmp_path):
    first = conv.create(now=T0)
    assert conv.create(now=T0 + 1)["id"] == first["id"]          # closing a fresh conversation adds no file
    assert len(conv.list_conversations()) == 1


# ---------------------------------------------------------------------------
# A stored reply found after a mark, and shortened (v0.2.105): a dropped paused reply keeps only what was spoken
# ---------------------------------------------------------------------------
def reply(text, now=T0, **extra):
    return conv.append({"role": "assistant", "text": text, "engine": "local", "model": "m", **extra}, now=now)


def test_reply_since_finds_the_last_reply_added_after_the_mark(tmp_path):
    user("first question", now=T0)
    mark = conv.mark()
    user("second question", now=T0 + 1)
    reply("Answer one. Answer two.", now=T0 + 2)
    ref = conv.reply_since(mark)
    assert ref is not None and ref[0] == conv.current()["id"]
    assert conv.reply_since(conv.mark()) is None                  # nothing added after this mark


def test_trim_reply_shortens_the_stored_reply_and_keeps_its_other_keys(tmp_path):
    user("question", now=T0)
    mark = conv.mark()
    reply("One. Two.", now=T0 + 1)
    conv.trim_reply(conv.reply_since(mark), "One.")
    last = conv.current()["turns"][-1]
    assert last["text"] == "One." and last["model"] == "m" and last["role"] == "assistant"


def test_trim_reply_to_nothing_removes_the_turn(tmp_path):
    user("question", now=T0)
    mark = conv.mark()
    reply("Not one word was spoken.", now=T0 + 1)
    conv.trim_reply(conv.reply_since(mark), "")
    assert [t["role"] for t in conv.current()["turns"]] == ["user"]


def test_trim_reply_keeps_a_private_turn_private(tmp_path):
    user("question", now=T0)
    mark = conv.mark()
    reply("Private. Spoken half.", now=T0 + 1, private=True)
    conv.trim_reply(conv.reply_since(mark), "Private.")
    last = conv.current()["turns"][-1]
    assert last["text"] == "Private." and last.get("private") is True


def test_trim_reply_works_on_a_conversation_that_is_no_longer_current(tmp_path):
    user("question", now=T0)
    mark = conv.mark()
    reply("One. Two.", now=T0 + 1)
    ref = conv.reply_since(mark)
    conv.create(now=T0 + 5)                                       # a new conversation becomes the current one
    user("a new conversation's question", now=T0 + 6)
    assert conv.current()["id"] != ref[0]
    conv.trim_reply(ref, "One.")
    old = conv._load(conv._path(ref[0]))
    assert old["turns"][ref[1]]["text"] == "One."
    assert conv.current()["turns"][0]["text"] == "a new conversation's question"
