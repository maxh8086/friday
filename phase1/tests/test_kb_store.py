"""kb_store: the memory database. Storage, matching, word search, forget and replace. Made-up data only."""

import sqlite3

import pytest

import kb_store
from kb_store import KBError

T0 = 1_767_000_000.0   # a fixed time, so no test depends on the clock


def parsed(subject, link, obj, s_type="Person", o_type="Project", s_alt=(), o_alt=()):
    return {
        "subject": {"name": subject, "type": s_type, "other_names": list(s_alt)},
        "link": link,
        "object": {"name": obj, "type": o_type, "other_names": list(o_alt)},
    }


def test_storage_file_is_created_at_kb_store_path(tmp_path):
    assert str(kb_store.PATH).startswith(str(tmp_path))   # conftest points it at a temporary folder
    kb_store.remember(parsed("Kavya", "helps_with", "SVM project"), "Kavya helps with the SVM project.", now=T0)
    assert kb_store.PATH.exists()
    conn = sqlite3.connect(kb_store.PATH)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table')")}
        version = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()[0]
    finally:
        conn.close()
    assert {"meta", "thing", "alias", "link", "search_text"} <= tables
    assert version == "1"


def test_remember_saves_fact_and_returns_it():
    fact = kb_store.remember(parsed("Kavya", "helps_with", "SVM project"),
                             "Kavya helps with the SVM project.", now=T0)
    assert fact.note == "Kavya helps with the SVM project."
    assert fact.subject == "Kavya"
    assert fact.rel == "helps_with"
    assert fact.object == "SVM project"
    assert fact.source_kind == "said"
    assert fact.created_at == T0
    assert fact.private is False
    assert kb_store.get(fact.id) == fact


def test_saying_the_same_sentence_again_gives_the_same_fact():
    a = kb_store.remember(parsed("Kavya", "helps_with", "SVM project"), "Kavya helps with SVM.", now=T0)
    b = kb_store.remember(parsed("Kavya", "helps_with", "SVM project"), "Kavya helps with SVM.", now=T0 + 60)
    assert a.id == b.id
    thing = kb_store.find_things("Kavya")[0]
    assert len(kb_store.facts_about(thing)) == 1


def test_names_match_ignoring_case_and_by_alias():
    kb_store.remember(parsed("Kavya", "helps_with", "SVM project", s_alt=["कव्या"]), "Kavya helps with SVM.", now=T0)
    kb_store.remember(parsed("kavya", "likes", "tea", o_type="Topic"), "kavya likes tea.", now=T0 + 1)
    kb_store.remember(parsed("कव्या", "note", "exam", o_type="Event"), "कव्या की परीक्षा कल है।", now=T0 + 2)
    ids = kb_store.find_things("Kavya")
    assert len(ids) == 1
    assert len(kb_store.facts_about(ids[0])) == 3


def test_new_other_names_become_aliases():
    kb_store.remember(parsed("Arjun", "member_of", "Northwind Labs", o_type="Organisation",
                             s_alt=["अर्जुन"]), "Arjun is a member of Northwind Labs.", now=T0)
    assert kb_store.find_things("अर्जुन ने कहा") == kb_store.find_things("Arjun")


def test_mail_and_calendar_facts_are_private():
    private = kb_store.remember(parsed("Ravi", "note", "interview", o_type="Event"),
                                "Ravi interview on Monday", source_kind="mail", source_ref="msg-1", now=T0)
    public = kb_store.remember(parsed("Ravi", "note", "lunch", o_type="Event"),
                               "Ravi lunch on Friday", now=T0 + 1)
    assert private.private is True
    assert public.private is False


def test_find_things_matches_whole_words_only():
    kb_store.remember(parsed("Ravi", "helps_with", "SVM project", s_alt=["रवि"]), "Ravi helps with SVM.", now=T0)
    ids = kb_store.find_things("रवि ने SVM project पर काम किया")
    assert len(ids) == 2
    assert kb_store.find_things("Raviraj is here") == []
    assert kb_store.find_things("") == []


def test_you_never_matches_the_word_you():
    kb_store.remember(parsed("You", "note", "peanut allergy", s_type="Person", o_type="Topic"),
                      "I am allergic to peanuts.", now=T0)
    assert kb_store.find_things("Do you remember this?") == []
    assert kb_store.find_things("you know what") == []


def test_facts_about_is_both_directions_newest_first():
    f1 = kb_store.remember(parsed("Ravi", "helps_with", "SVM project"), "Ravi helps with SVM.", now=T0)
    f2 = kb_store.remember(parsed("Priya", "works_on", "SVM project"), "Priya works on SVM.", now=T0 + 10)
    project = kb_store.find_things("SVM project")[0]
    assert [f.id for f in kb_store.facts_about(project)] == [f2.id, f1.id]
    ravi = kb_store.find_things("Ravi")[0]
    assert [f.id for f in kb_store.facts_about(ravi)] == [f1.id]


def test_you_facts_returns_only_the_facts_of_you():
    kb_store.remember(parsed("You", "note", "birthday 14 March", o_type="Event"), "My birthday is on 14 March.", now=T0)
    kb_store.remember(parsed("Ravi", "helps_with", "SVM project"), "Ravi helps with SVM.", now=T0 + 1)
    facts = kb_store.you_facts()
    assert [f.note for f in facts] == ["My birthday is on 14 March."]


def test_search_finds_by_word_and_drops_common_words():
    kb_store.remember(parsed("Ravi", "helps_with", "SVM project"), "Ravi helps with the SVM project.", now=T0)
    kb_store.remember(parsed("Priya", "works_on", "Lantern app"), "Priya works on the Lantern app.", now=T0 + 1)
    found = kb_store.search("what do you know about Ravi?")
    assert [f.subject for f in found] == ["Ravi"]
    assert [f.subject for f in kb_store.search("SVM")] == ["Ravi"]


def test_hindi_word_is_one_word_not_split_into_letters():
    kb_store.remember(parsed("Ravi", "note", "दोस्त", o_type="Topic"), "रवि मेरा दोस्त है।", now=T0)
    assert [f.subject for f in kb_store.search("दोस्त")] == ["Ravi"]
    assert kb_store.search("दोस") == []
    assert kb_store.search("मेरा दोस्त") != []


def test_search_with_no_usable_word_returns_empty_and_never_raises():
    kb_store.remember(parsed("Ravi", "helps_with", "SVM project"), "Ravi helps with SVM.", now=T0)
    assert kb_store.search("") == []
    assert kb_store.search("?!  ...") == []
    assert kb_store.search("क्या के का की बारे में है") == []
    assert kb_store.search("what do you know about the") == []
    for odd in ['AND OR NOT', '"', '*', 'NEAR(', 'col:x', 'a" OR "b', "'; DROP TABLE link; --"]:
        assert isinstance(kb_store.search(odd), list)
    assert [f.subject for f in kb_store.search("Ravi")] == ["Ravi"]


def test_search_open_only_leaves_out_private_facts():
    kb_store.remember(parsed("Ravi", "note", "invoice", o_type="Topic"), "Ravi sent an invoice.",
                      source_kind="mail", now=T0)
    kb_store.remember(parsed("Priya", "note", "invoice", o_type="Topic"), "Priya asked about the invoice.", now=T0 + 1)
    everything = kb_store.search("invoice")
    open_only = kb_store.search("invoice", open_only=True)
    assert len(everything) == 2
    assert [f.subject for f in open_only] == ["Priya"]
    thing = kb_store.find_things("Ravi")[0]
    assert kb_store.facts_about(thing, open_only=True) == []


def test_forget_removes_the_fact_its_search_text_and_unused_things():
    f = kb_store.remember(parsed("Ravi", "helps_with", "SVM project"), "Ravi helps with SVM.", now=T0)
    kb_store.remember(parsed("Priya", "works_on", "SVM project"), "Priya works on SVM.", now=T0 + 1)
    assert kb_store.forget([f.id]) == 1
    assert kb_store.get(f.id) is None
    assert kb_store.find_things("Ravi") == []
    assert [x.subject for x in kb_store.search("Ravi")] == []
    # the project is still used by Priya's fact, so it stays
    assert kb_store.find_things("SVM project") != []
    assert kb_store.forget([9999]) == 0


def test_replace_ends_the_old_fact_and_adds_the_new_one():
    old = kb_store.remember(parsed("Ravi", "helps_with", "SVM project"), "Ravi helps with SVM.", now=T0)
    new = kb_store.replace(old.id, parsed("Ravi", "works_on", "Lantern app"), "Ravi works on the Lantern app.")
    assert kb_store.get(old.id) is None
    assert kb_store.get(new.id).note == "Ravi works on the Lantern app."
    ravi = kb_store.find_things("Ravi")[0]
    assert [f.id for f in kb_store.facts_about(ravi)] == [new.id]
    assert kb_store.search("SVM") == []
    assert [f.id for f in kb_store.search("Lantern")] == [new.id]


def test_file_that_cannot_be_opened_is_kept_and_raises_kberror(tmp_path, monkeypatch):
    path = tmp_path / "damaged" / "memory.db"
    path.parent.mkdir()
    original = b"this is not a database" * 50
    path.write_bytes(original)
    monkeypatch.setattr(kb_store, "PATH", path)
    with pytest.raises(KBError):
        kb_store.search("anything")
    with pytest.raises(KBError):
        kb_store.remember(parsed("Ravi", "helps_with", "SVM project"), "Ravi helps with SVM.", now=T0)
    assert path.read_bytes() == original


def test_a_folder_where_the_file_should_be_raises_kberror(tmp_path, monkeypatch):
    path = tmp_path / "memory.db"
    path.mkdir()
    monkeypatch.setattr(kb_store, "PATH", path)
    with pytest.raises(KBError):
        kb_store.find_things("Ravi")
    assert path.is_dir()
