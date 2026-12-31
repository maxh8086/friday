"""Saving recent information: web facts are stored and labelled, and private can be set on a fact. Made-up data only."""

import sqlite3
from datetime import datetime

import kb_search
import kb_store

NOW = datetime(2026, 12, 29, 10, 0).timestamp()   # shows as "29 Dec"


def parsed(subject, link, obj, s_type="Person", o_type="Project", s_alt=(), o_alt=()):
    return {
        "subject": {"name": subject, "type": s_type, "other_names": list(s_alt)},
        "link": link,
        "object": {"name": obj, "type": o_type, "other_names": list(o_alt)},
    }


def test_a_web_fact_is_filed_by_type_and_keeps_its_addresses(tmp_path):
    fact = kb_store.remember(parsed("GQ-7", "note", "Example Labs", o_alt=("EL",)), "The GQ-7 is made by Example Labs.",
                             "web", "https://example.com/a", now=NOW)
    assert (fact.source_kind, fact.private, fact.subject) == ("web", False, "GQ-7")
    assert kb_store.source_ref(fact.id) == "https://example.com/a"
    assert kb_store.find_things("EL") == []


def test_a_web_fact_keeps_several_addresses_on_separate_lines(tmp_path):
    fact = kb_store.remember(parsed("GQ-7", "note", "Example Labs"), "The GQ-7 is made by Example Labs.",
                             "web", ["https://example.com/a", "https://news.example.org/b"], now=NOW)
    assert kb_store.source_ref(fact.id) == "https://example.com/a\nhttps://news.example.org/b"


def test_source_ref_of_an_unknown_fact_is_empty(tmp_path):
    assert kb_store.source_ref(999) == ""


def test_site_names_are_hosts_without_www_no_repeats_at_most_three(tmp_path):
    urls = ["https://www.example.com/a", "https://example.com/b", "https://news.example.org/x",
            "https://a.test/", "https://b.test/"]
    assert kb_store.site_names(urls) == "example.com, news.example.org, a.test"
    assert kb_store.site_names([]) == ""
    assert kb_store.site_names([""]) == ""


def test_a_private_fact_is_left_out_of_open_lookups(tmp_path):
    kb_store.remember(parsed("Ravi", "note", "SVM"), "Ravi earns a bonus for SVM.", private=True)
    assert kb_search.known_facts("Ravi SVM", open_only=True) == ""


def test_a_web_fact_goes_under_its_own_heading_with_source_and_date(tmp_path):
    kb_store.remember(parsed("GQ-7", "note", "Example Labs"), "The GQ-7 is made by Example Labs.",
                      "web", "https://www.example.com/a", now=NOW)
    assert kb_search.known_facts("who makes the GQ-7", open_only=True) == \
        kb_search.WEB_HEADER + "\n- The GQ-7 is made by Example Labs. (from example.com, saved 29 Dec)"


def test_a_web_fact_with_no_address_says_its_source_is_unknown(tmp_path):
    kb_store.remember(parsed("GQ-7", "note", "Example Labs"), "The GQ-7 is made by Example Labs.",
                      "web", "", now=NOW)
    assert kb_search.known_facts("who makes the GQ-7", open_only=True) == \
        kb_search.WEB_HEADER + "\n- The GQ-7 is made by Example Labs. (source unknown, saved 29 Dec)"


def test_a_web_fact_never_adds_names_to_things(tmp_path):
    kb_store.remember(parsed("GQ-7", "note", "Example Labs", s_alt=("Gee Cue",), o_alt=("EL",)),
                      "The GQ-7 is made by Example Labs.", "web", "https://example.com/a", now=NOW)
    assert kb_store.find_things("Gee Cue") == []
    assert kb_store.find_things("EL") == []


def test_a_new_private_fact_and_its_things_are_private(tmp_path):
    fact = kb_store.remember(parsed("Ravi", "note", "SVM"), "Ravi earns a bonus for SVM.", private=True, now=NOW)
    assert fact.private is True
    conn = sqlite3.connect(kb_store.PATH)
    try:
        things = conn.execute("SELECT private FROM thing").fetchall()
    finally:
        conn.close()
    assert things and all(row[0] == 1 for row in things)


def test_private_on_a_fact_already_saved_as_open_makes_it_private(tmp_path):
    first = kb_store.remember(parsed("Ravi", "note", "SVM"), "Ravi earns a bonus for SVM.", now=NOW)
    assert first.private is False
    kb_store.save_vectors([(first.id, [0.1, 0.2, 0.3], False)])
    again = kb_store.remember(parsed("Ravi", "note", "SVM"), "Ravi earns a bonus for SVM.", private=True, now=NOW + 1)
    assert again.id == first.id
    assert again.private is True
    assert kb_store.search("bonus", open_only=True) == []
    assert [f.id for f in kb_store.search("bonus")] == [first.id]
    assert kb_search.known_facts("Ravi SVM", open_only=True) == ""
    conn = sqlite3.connect(kb_store.PATH)
    try:
        link_private = conn.execute("SELECT private FROM link WHERE id = ?", (first.id,)).fetchone()[0]
        text_private = conn.execute("SELECT private FROM search_text WHERE link_id = ?", (first.id,)).fetchall()
        vec_private = conn.execute("SELECT private FROM search_vec WHERE link_id = ?", (first.id,)).fetchall()
    finally:
        conn.close()
    assert link_private == 1
    assert text_private == [(1,)]
    assert vec_private == [(1,)]


def test_saving_an_open_fact_again_without_private_leaves_it_open(tmp_path):
    first = kb_store.remember(parsed("Ravi", "note", "SVM"), "Ravi earns a bonus for SVM.", now=NOW)
    again = kb_store.remember(parsed("Ravi", "note", "SVM"), "Ravi earns a bonus for SVM.", now=NOW + 1)
    assert again.id == first.id and again.private is False
    assert [f.id for f in kb_store.search("bonus", open_only=True)] == [first.id]


def test_told_facts_and_web_facts_are_under_their_own_headings(tmp_path):
    kb_store.remember(parsed("GQ-7", "note", "Example Labs"), "The GQ-7 is made by Example Labs.",
                      "web", "https://example.com/a", now=NOW)
    kb_store.remember(parsed("GQ-7", "note", "my order"), "My GQ-7 order arrives on Monday.", now=NOW + 1)
    text = kb_search.known_facts("GQ-7", open_only=True)
    assert text == (kb_search.HEADER + "\n- My GQ-7 order arrives on Monday. (saved 29 Dec)\n\n"
                    + kb_search.WEB_HEADER + "\n- The GQ-7 is made by Example Labs. (from example.com, saved 29 Dec)")
