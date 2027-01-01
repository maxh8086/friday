"""
Tests for the sync parts of kb_store: the read-only switch, the snapshot, the restore and the unsent copy. Made-up
facts only, and the database is the temporary one conftest gives each test.
"""

import logging
import sqlite3
import threading
import time

import pytest

import kb_store
from kb_store import KBError

T0 = 1_767_000_000.0


@pytest.fixture(autouse=True)
def writable_after_each_test():
    yield
    kb_store.set_read_only(False)


def parsed(subject, link, obj):
    return {
        "subject": {"name": subject, "type": "Person", "other_names": []},
        "link": link,
        "object": {"name": obj, "type": "Project", "other_names": []},
    }


def _remember(name, obj, now=T0):
    return kb_store.remember(parsed(name, "helps_with", obj), f"{name} helps with {obj}.", now=now)


def _copy_of_live(tmp_path, name="copy.db"):
    target = tmp_path / name
    kb_store.snapshot(target)
    return target


def test_read_only_refuses_remember_and_forget():
    fact = _remember("Kavya", "SVM project")
    kb_store.set_read_only(True)
    assert kb_store.read_only() is True
    with pytest.raises(KBError):
        _remember("Ravi", "Tea project")
    with pytest.raises(KBError):
        kb_store.forget([fact.id])
    assert kb_store.get(fact.id) == fact          # the refused forget changed nothing


def test_read_only_still_searches():
    fact = _remember("Kavya", "SVM project")
    kb_store.set_read_only(True)
    found = kb_store.search("SVM")
    assert [f.id for f in found] == [fact.id]


def test_count_asked_is_quiet_when_read_only(caplog):
    _remember("Kavya", "SVM project")
    kb_store.set_read_only(True)
    with caplog.at_level(logging.WARNING, logger="kb_store"):
        assert kb_store.count_asked("Kavya", T0) == 0
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []


def test_snapshot_then_restore_gives_same_facts(tmp_path):
    kept = _remember("Kavya", "SVM project")
    copy = _copy_of_live(tmp_path)
    later = _remember("Ravi", "Tea project")
    kb_store.set_read_only(True)                  # a secondary restores while read-only
    kb_store.restore_from(copy)
    assert kb_store.get(kept.id) == kept
    assert kb_store.get(later.id) is None         # the restore replaced the whole memory, not part of it
    assert kb_store.read_only() is True


def test_restore_keeps_local_llama_path(tmp_path):
    kb_store.meta_set("llama_server_path", "C:/local/llama-server.exe")
    _remember("Kavya", "SVM project")
    copy = _copy_of_live(tmp_path)
    conn = sqlite3.connect(copy)
    try:
        conn.execute("UPDATE meta SET value = 'C:/other-pc/llama.exe' WHERE key = 'llama_server_path'")
        conn.commit()
    finally:
        conn.close()
    kb_store.restore_from(copy)
    assert kb_store.meta_get("llama_server_path") == "C:/local/llama-server.exe"


def test_extra_table_or_column_is_unknown_layout(tmp_path):
    _remember("Kavya", "SVM project")
    newer_table = _copy_of_live(tmp_path, "newer_table.db")
    conn = sqlite3.connect(newer_table)
    conn.execute("CREATE TABLE future_thing (id INTEGER)")
    conn.commit()
    conn.close()
    assert kb_store.unknown_layout(newer_table) is True

    newer_column = _copy_of_live(tmp_path, "newer_column.db")
    conn = sqlite3.connect(newer_column)
    conn.execute("ALTER TABLE thing ADD COLUMN colour TEXT")
    conn.commit()
    conn.close()
    assert kb_store.unknown_layout(newer_column) is True
    assert kb_store.unknown_layout(kb_store.PATH) is False


def test_older_layout_is_accepted(tmp_path):
    _remember("Kavya", "SVM project")
    older = _copy_of_live(tmp_path, "older.db")
    conn = sqlite3.connect(older)
    conn.execute("DROP TABLE summary")
    conn.commit()
    conn.close()
    assert kb_store.unknown_layout(older) is False


def test_keep_unsent_never_overwrites(tmp_path):
    _remember("Kavya", "SVM project")
    first = kb_store.keep_unsent()
    first_bytes = first.read_bytes()
    second = kb_store.keep_unsent()
    third = kb_store.keep_unsent()
    assert first.name == "memory.db.unsent"
    assert second.name == "memory.db.unsent-2"
    assert third.name == "memory.db.unsent-3"
    assert len({first, second, third}) == 3
    assert first.read_bytes() == first_bytes      # the earlier copy is still the same file
    assert all(p.parent == kb_store.PATH.parent for p in (first, second, third))


def test_restore_while_another_connection_reads(tmp_path):
    _remember("Kavya", "SVM project")
    copy = _copy_of_live(tmp_path)
    _remember("Ravi", "Tea project")
    seen = {}

    def reader():
        conn = sqlite3.connect(kb_store.PATH)
        try:
            conn.execute("BEGIN")
            seen["before"] = conn.execute("SELECT count(*) FROM link").fetchone()[0]
            time.sleep(0.3)                       # the restore waits for this read to end
            seen["after"] = conn.execute("SELECT count(*) FROM link").fetchone()[0]
            conn.execute("COMMIT")
        finally:
            conn.close()

    thread = threading.Thread(target=reader)
    thread.start()
    time.sleep(0.1)
    kb_store.restore_from(copy)
    thread.join()
    assert seen["before"] == seen["after"]        # the reader saw one whole memory, never half a restore
    assert seen["before"] == 2
    assert kb_store.search("Tea") == []           # and the restore did land once the reader was done
