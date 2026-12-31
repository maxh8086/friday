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


# ---------------------------------------------------------------------------
# Meaning search (M3): vectors kept in search_vec, searched with sqlite-vec's vec_distance_cosine
# ---------------------------------------------------------------------------
import logging  # noqa: E402
import sys  # noqa: E402


def _fact(subject, note, now=T0, private=False):
    fact = kb_store.remember(parsed(subject, "note", "topic", o_type="Topic"), note, now=now,
                             source_kind="mail" if private else "said")
    return fact


def test_search_vec_table_is_in_the_schema(tmp_path):
    kb_store.remember(parsed("Kavya", "helps_with", "SVM project"), "Kavya helps with the SVM project.", now=T0)
    conn = sqlite3.connect(kb_store.PATH)
    try:
        columns = [r[1] for r in conn.execute("PRAGMA table_info(search_vec)")]
    finally:
        conn.close()
    assert columns == ["link_id", "vec", "private"]


def test_facts_without_vectors_are_listed_until_saved(real_sqlite_vec):
    a = _fact("Ravi", "Ravi is helping me with SVM.")
    b = _fact("Priya", "Priya works on the Lantern app.")
    assert {row[0] for row in kb_store.facts_without_vectors(32)} == {a.id, b.id}
    kb_store.save_vectors([(a.id, [1.0, 0.0, 0.0], False)])
    assert [row[0] for row in kb_store.facts_without_vectors(32)] == [b.id]


def test_facts_without_vectors_gives_id_note_and_private(real_sqlite_vec):
    fact = _fact("Ravi", "Ravi interview is on Monday.", private=True)
    assert kb_store.facts_without_vectors(32) == [(fact.id, "Ravi interview is on Monday.", True)]


def test_save_vectors_skips_a_fact_that_is_gone(real_sqlite_vec):
    fact = _fact("Ravi", "Ravi is helping me with SVM.")
    kb_store.forget([fact.id])
    kb_store.save_vectors([(fact.id, [1.0, 0.0], False)])
    conn = sqlite3.connect(kb_store.PATH)
    try:
        assert conn.execute("SELECT COUNT(*) FROM search_vec").fetchone()[0] == 0
    finally:
        conn.close()


def test_meaning_search_returns_best_first(real_sqlite_vec):
    a = _fact("Ravi", "Ravi is helping me with SVM.")
    b = _fact("Priya", "Priya works on the Lantern app.")
    kb_store.save_vectors([(a.id, [1.0, 0.0, 0.0], False), (b.id, [0.6, 0.8, 0.0], False)])
    found = kb_store.search_meaning([1.0, 0.0, 0.0], limit=10)
    assert [f.id for f in found] == [a.id, b.id]


def test_meaning_search_drops_similarity_below_the_threshold(real_sqlite_vec):
    a = _fact("Ravi", "Ravi is helping me with SVM.")
    b = _fact("Priya", "Priya works on the Lantern app.")
    kb_store.save_vectors([(a.id, [1.0, 0.0], False), (b.id, [0.0, 1.0], False)])   # similarity 1.0 and 0.0
    assert [f.id for f in kb_store.search_meaning([1.0, 0.0])] == [a.id]
    assert kb_store.search_meaning([1.0, 0.0], min_similarity=1.5) == []
    assert len(kb_store.search_meaning([1.0, 0.0], min_similarity=-1.0)) == 2


def test_meaning_search_limit(real_sqlite_vec):
    ids = []
    for i in range(5):
        ids.append(_fact(f"Friend{i}", f"Friend{i} is my friend.", now=T0 + i).id)
    kb_store.save_vectors([(i, [1.0, 0.0], False) for i in ids])
    assert len(kb_store.search_meaning([1.0, 0.0], limit=3)) == 3


def test_meaning_search_open_only_never_returns_private_rows(real_sqlite_vec):
    private = _fact("Ravi", "Ravi interview is on Monday.", private=True)
    open_fact = _fact("Priya", "Priya works on the Lantern app.")
    kb_store.save_vectors([(private.id, [1.0, 0.0], True), (open_fact.id, [1.0, 0.0], False)])
    both = {f.id for f in kb_store.search_meaning([1.0, 0.0])}
    assert both == {private.id, open_fact.id}
    assert [f.id for f in kb_store.search_meaning([1.0, 0.0], open_only=True)] == [open_fact.id]


def test_meaning_search_leaves_out_ended_and_forgotten_facts(real_sqlite_vec):
    old = _fact("Ravi", "Ravi is helping me with SVM.")
    kb_store.save_vectors([(old.id, [1.0, 0.0], False)])
    new = kb_store.replace(old.id, parsed("Ravi", "helps_with", "Lantern app"), "Ravi helps with the Lantern app.")
    kb_store.save_vectors([(new.id, [1.0, 0.0], False)])
    assert [f.id for f in kb_store.search_meaning([1.0, 0.0])] == [new.id]


def test_meaning_search_is_empty_without_sqlite_vec(monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "sqlite_vec", None)          # import fails, as when the package is missing
    monkeypatch.setattr(kb_store, "_vec_warned", False)
    fact = _fact("Ravi", "Ravi is helping me with SVM.")
    kb_store.save_vectors([(fact.id, [1.0, 0.0], False)])
    with caplog.at_level(logging.WARNING, logger="kb_store"):
        assert kb_store.search_meaning([1.0, 0.0]) == []
        assert kb_store.search_meaning([1.0, 0.0]) == []
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "Ravi" not in caplog.text


def test_meaning_search_with_the_real_sqlite_vec():
    fact = _fact("Ravi", "Ravi is helping me with SVM.")
    kb_store.save_vectors([(fact.id, [1.0, 0.0, 0.0], False)])
    assert [f.id for f in kb_store.search_meaning([1.0, 0.0, 0.0])] == [fact.id]


def test_forget_deletes_the_vectors(real_sqlite_vec):
    a = _fact("Ravi", "Ravi is helping me with SVM.")
    b = _fact("Priya", "Priya works on the Lantern app.")
    kb_store.save_vectors([(a.id, [1.0, 0.0], False), (b.id, [0.0, 1.0], False)])
    kb_store.forget([a.id])
    conn = sqlite3.connect(kb_store.PATH)
    try:
        assert [r[0] for r in conn.execute("SELECT link_id FROM search_vec")] == [b.id]
    finally:
        conn.close()


def test_replace_deletes_the_vector_of_the_ended_fact(real_sqlite_vec):
    old = _fact("Ravi", "Ravi is helping me with SVM.")
    kb_store.save_vectors([(old.id, [1.0, 0.0], False)])
    kb_store.replace(old.id, parsed("Ravi", "helps_with", "Lantern app"), "Ravi helps with the Lantern app.")
    conn = sqlite3.connect(kb_store.PATH)
    try:
        assert conn.execute("SELECT COUNT(*) FROM search_vec WHERE link_id = ?", (old.id,)).fetchone()[0] == 0
    finally:
        conn.close()


def test_has_facts_and_meta_set(real_sqlite_vec):
    assert kb_store.has_facts() is False
    _fact("Ravi", "Ravi is helping me with SVM.")
    assert kb_store.has_facts() is True
    kb_store.meta_set("llama_server_path", "C:/llama/llama-server.exe")
    kb_store.meta_set("llama_server_path", "D:/llama/llama-server.exe")
    assert kb_store.meta_get("llama_server_path") == "D:/llama/llama-server.exe"


# ---------------------------------------------------------------------------
# Calendar support (M6): open-only lookups, forget keeps unrelated people
# ---------------------------------------------------------------------------
def test_find_things_open_only_skips_private_things_and_aliases():
    kb_store.remember(parsed("Ravi", "note", "invoice", o_type="Topic"), "Ravi sent an invoice.",
                      source_kind="mail", now=T0)
    assert kb_store.find_things("Ravi") != []
    assert kb_store.find_things("Ravi", open_only=True) == []


def test_forget_keeps_unrelated_unused_people():
    f = kb_store.remember(parsed("Ravi", "helps_with", "SVM project"), "Ravi helps with SVM.", now=T0)
    conn = sqlite3.connect(kb_store.PATH)
    try:
        conn.execute("INSERT INTO thing (type, name, status, private, source_kind, source_ref, created_at) "
                     "VALUES ('Person', 'Mei Lin', 'confirmed', 0, 'said', '', ?)", (T0,))
        conn.commit()
    finally:
        conn.close()
    kb_store.forget([f.id])
    assert kb_store.find_things("Mei Lin") != []


# ---------------------------------------------------------------------------
# Grown ontology (M7): suggested, confirmed and refused types and links
# ---------------------------------------------------------------------------
def _set_status(name, status):
    with kb_store._db() as conn:
        conn.execute("UPDATE type_def SET status = ? WHERE name = ?", (status, name))


def test_type_def_table_is_in_the_schema():
    kb_store.defined_names("type")
    import sqlite3
    conn = sqlite3.connect(kb_store.PATH)
    try:
        columns = [row[1] for row in conn.execute("PRAGMA table_info(type_def)")]
    finally:
        conn.close()
    assert columns == ["name", "kind", "from_types", "to_types", "description", "status", "created_at"]


def test_suggest_stores_a_type_once_as_suggested():
    suggestion = {"kind": "type", "name": "Hobby", "description": "A regular activity done for fun."}
    assert kb_store.suggest(suggestion) is True
    assert kb_store.suggest(suggestion) is False
    assert kb_store.defined_names("type") == ["Hobby"]
    assert kb_store.grown() == {"types": [], "links": {}}


def test_suggested_link_stores_its_types_as_comma_text():
    suggestion = {"kind": "link", "name": "practises", "description": "Does the activity regularly."}
    assert kb_store.suggest(suggestion, ("Person",), ("Hobby", "Topic")) is True
    with kb_store._db() as conn:
        row = conn.execute("SELECT from_types, to_types FROM type_def WHERE name = 'practises'").fetchone()
    assert row == ("Person", "Hobby,Topic")
    assert kb_store.defined_names("link") == ["practises"]


def test_grown_lists_only_confirmed_types_and_links():
    kb_store.suggest({"kind": "type", "name": "Hobby", "description": "A regular activity."})
    kb_store.suggest({"kind": "link", "name": "practises", "description": "Does it regularly."}, ("Person",), ("Hobby",))
    assert kb_store.grown() == {"types": [], "links": {}}
    _set_status("Hobby", "confirmed")
    _set_status("practises", "confirmed")
    assert kb_store.grown() == {"types": ["Hobby"], "links": {"practises": (("Person",), ("Hobby",))}}


def test_refused_suggestion_stays_refused_and_is_not_added_again():
    suggestion = {"kind": "type", "name": "Hobby", "description": "A regular activity."}
    kb_store.suggest(suggestion)
    _set_status("Hobby", "refused")
    assert kb_store.suggest(suggestion) is False
    with kb_store._db() as conn:
        rows = conn.execute("SELECT status FROM type_def WHERE name = 'Hobby'").fetchall()
    assert rows == [("refused",)]
    assert kb_store.grown() == {"types": [], "links": {}}
