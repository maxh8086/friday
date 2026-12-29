"""kb_search: the "Known facts" text that goes into the prompt. Made-up data only."""

import logging
import sqlite3
from datetime import datetime

import pytest

import kb_search
import kb_store
from kb_store import KBError

SAVED = datetime(2026, 12, 29, 10, 0).timestamp()   # shows as "29 Dec"
HEADER = "Known facts the user told you (use them only when they are relevant):"


def parsed(subject, link, obj, s_type="Person", o_type="Project", s_alt=(), o_alt=()):
    return {
        "subject": {"name": subject, "type": s_type, "other_names": list(s_alt)},
        "link": link,
        "object": {"name": obj, "type": o_type, "other_names": list(o_alt)},
    }


def test_nothing_saved_gives_empty_text():
    assert kb_search.known_facts("What do you know about Ravi?") == ""


def test_facts_are_listed_under_the_header_with_the_saved_date():
    kb_store.remember(parsed("Ravi", "helps_with", "SVM project"), "Ravi helps with the SVM project.", now=SAVED)
    text = kb_search.known_facts("What do you know about Ravi?")
    assert text == HEADER + "\n- Ravi helps with the SVM project. (saved 29 Dec)"


def test_facts_of_the_named_thing_come_first():
    kb_store.remember(parsed("Priya", "works_on", "SVM project"), "Priya works on the SVM project.", now=SAVED)
    kb_store.remember(parsed("Ravi", "helps_with", "Lantern app"), "Ravi helps with the Lantern app.", now=SAVED + 1)
    lines = kb_search.known_facts("Ravi and the SVM").splitlines()[1:]
    assert lines[0].startswith("- Ravi helps with the Lantern app.")
    assert lines[1].startswith("- Priya works on the SVM project.")


def test_a_fact_found_twice_is_listed_once():
    kb_store.remember(parsed("Ravi", "helps_with", "SVM project"), "Ravi helps with the SVM project.", now=SAVED)
    text = kb_search.known_facts("Ravi SVM project")
    assert text.count("Ravi helps with the SVM project.") == 1


def test_budget_keeps_only_whole_lines_within_the_limit():
    for i in range(30):
        kb_store.remember(parsed(f"Friend{i}", "note", f"detail {i} about the SVM project", o_type="Topic"),
                          f"Friend{i} has a long detail about the SVM project number {i}.", now=SAVED + i)
    text = kb_search.known_facts("SVM project", budget=400)
    assert len(text) <= 400
    lines = text.splitlines()
    assert lines[0] == HEADER
    assert len(lines) > 2
    assert all(line.startswith("- ") and line.endswith("(saved 29 Dec)") for line in lines[1:])


def test_a_budget_too_small_for_one_line_gives_empty_text():
    kb_store.remember(parsed("Ravi", "helps_with", "SVM project"), "Ravi helps with the SVM project.", now=SAVED)
    assert kb_search.known_facts("Ravi", budget=40) == ""


def test_private_facts_are_left_out_when_open_only():
    kb_store.remember(parsed("Ravi", "note", "interview", o_type="Event"), "Ravi interview is on Monday.",
                      source_kind="mail", now=SAVED)
    assert "interview" in kb_search.known_facts("Ravi interview")
    assert kb_search.known_facts("Ravi interview", open_only=True) == ""


def test_a_damaged_database_gives_empty_text_and_logs_no_user_words(tmp_path, monkeypatch, caplog):
    path = tmp_path / "memory.db"
    path.mkdir()                                    # cannot be opened as a database
    monkeypatch.setattr(kb_store, "PATH", path)
    with caplog.at_level(logging.WARNING, logger="kb_search"):
        assert kb_search.known_facts("Ravi secret question") == ""
    assert any(r.levelno == logging.WARNING for r in caplog.records)
    assert "secret" not in caplog.text and "Ravi" not in caplog.text


def test_a_sqlite_error_gives_empty_text(monkeypatch, caplog):
    def broken(*args, **kwargs):
        raise sqlite3.DatabaseError("database disk image is malformed")
    monkeypatch.setattr(kb_store, "search", broken)
    with caplog.at_level(logging.WARNING, logger="kb_search"):
        assert kb_search.known_facts("Ravi") == ""
    assert "Ravi" not in caplog.text


def test_kberror_gives_empty_text(monkeypatch):
    def broken(*args, **kwargs):
        raise KBError("cannot open")
    monkeypatch.setattr(kb_store, "find_things", broken)
    assert kb_search.known_facts("Ravi") == ""
