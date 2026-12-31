"""Memory panel: the facts the screen shows (kb_store.panel_facts), the memory socket messages (server.py) and the
two HUD pages (read as text). Made-up data only; conftest points kb_store.PATH at a temporary folder.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_memory_panel.py -q -p no:cacheprovider
"""

import sqlite3

import kb_store

T0 = 1_767_000_000.0


def parsed(subject, link, obj, s_type="Person", o_type="Project"):
    return {
        "subject": {"name": subject, "type": s_type, "other_names": []},
        "link": link,
        "object": {"name": obj, "type": o_type, "other_names": []},
    }


def add(subject, link, obj, said, at, private=None, source_kind="said"):
    return kb_store.remember(parsed(subject, link, obj), said, source_kind=source_kind, now=at, private=private)


def sql(statement, params=()):
    conn = sqlite3.connect(kb_store.PATH)
    try:
        with conn:
            conn.execute(statement, params)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Task 1: kb_store.panel_facts
# ---------------------------------------------------------------------------
def test_panel_facts_on_empty_database_is_empty():
    assert kb_store.panel_facts(include_private=True) == ([], 0)
    assert kb_store.panel_facts(include_private=False) == ([], 0)


def test_panel_facts_newest_first():
    a = add("Mira", "likes", "tea", "Mira likes tea.", T0)
    b = add("Mira", "works_on", "Atlas", "Mira works on Atlas.", T0 + 100)
    c = add("Ravi", "helps_with", "Atlas", "Ravi helps with Atlas.", T0 + 50)
    facts, hidden = kb_store.panel_facts(include_private=True)
    assert [f.id for f in facts] == [b.id, c.id, a.id]
    assert hidden == 0


def test_panel_facts_same_time_orders_by_id_descending():
    a = add("Mira", "likes", "tea", "Mira likes tea.", T0)
    b = add("Ravi", "likes", "coffee", "Ravi likes coffee.", T0)
    facts, _ = kb_store.panel_facts(include_private=True)
    assert [f.id for f in facts] == [b.id, a.id]


def test_panel_facts_leaves_out_forgotten_and_replaced_facts():
    old = add("Mira", "likes", "tea", "Mira likes tea.", T0)
    gone = add("Ravi", "likes", "coffee", "Ravi likes coffee.", T0 + 1)
    kept = add("Ana", "likes", "juice", "Ana likes juice.", T0 + 2)
    kb_store.forget([gone.id])
    new = kb_store.replace(old.id, parsed("Mira", "likes", "green tea"), "Mira likes green tea.")
    ids = [f.id for f in kb_store.panel_facts(include_private=True)[0]]
    assert old.id not in ids
    assert gone.id not in ids
    assert kept.id in ids
    assert new.id in ids


def test_panel_facts_hides_private_and_counts_them():
    open_fact = add("Mira", "likes", "tea", "Mira likes tea.", T0)
    secret = add("Asha", "has", "Blue Notebook", "Asha has a Blue Notebook.", T0 + 1, private=True)
    other = add("Dev", "trains", "Falcon", "Dev trains Falcon.", T0 + 2, private=True)
    facts, hidden = kb_store.panel_facts(include_private=False)
    assert [f.id for f in facts] == [open_fact.id]
    assert hidden == 2
    assert secret.id not in [f.id for f in facts]
    assert other.id not in [f.id for f in facts]


def test_panel_facts_including_private_returns_them_with_zero_count():
    add("Mira", "likes", "tea", "Mira likes tea.", T0)
    secret = add("Asha", "has", "Blue Notebook", "Asha has a Blue Notebook.", T0 + 1, private=True)
    facts, hidden = kb_store.panel_facts(include_private=True)
    assert secret.id in [f.id for f in facts]
    assert hidden == 0
    private_row = next(f for f in facts if f.id == secret.id)
    assert private_row.private is True


def test_panel_facts_all_private_and_locked_gives_no_rows():
    add("Asha", "has", "Blue Notebook", "Asha has a Blue Notebook.", T0, private=True)
    assert kb_store.panel_facts(include_private=False) == ([], 1)


def test_panel_facts_leaves_out_calendar_rows_and_does_not_count_them():
    kb_store.remember(parsed("Mira", "attends", "Review"), "Mira attends Review on Monday.",
                      source_kind="calendar", now=T0, private=True)
    open_fact = add("Ravi", "likes", "coffee", "Ravi likes coffee.", T0 + 1)
    # A calendar row can also be stored without the private flag; it must not show either way.
    cal = add("Dev", "attends", "Standup", "Dev attends Standup.", T0 + 2, source_kind="calendar")
    for include in (True, False):
        facts, hidden = kb_store.panel_facts(include_private=include)
        ids = [f.id for f in facts]
        assert cal.id not in ids
        assert [f.source_kind for f in facts] == ["said"]
        assert open_fact.id in ids
        assert hidden == 0


def test_panel_facts_calendar_row_inserted_by_sql_is_not_listed(tmp_path):
    fact = add("Mira", "likes", "tea", "Mira likes tea.", T0)
    sql("UPDATE link SET source_kind = 'calendar', private = 1 WHERE id = ?", (fact.id,))
    assert kb_store.panel_facts(include_private=True) == ([], 0)
    assert kb_store.panel_facts(include_private=False) == ([], 0)


def test_panel_facts_rows_keep_the_fields_the_screen_needs():
    fact = add("Mira", "works_on", "Atlas", "Mira works on Atlas.", T0, source_kind="web")
    (row,), hidden = kb_store.panel_facts(include_private=True)
    assert row == fact
    assert row.note == "Mira works on Atlas."
    assert row.source_kind == "web"
    assert row.created_at == T0
    assert hidden == 0


def test_panel_facts_unreadable_database_raises_kberror(tmp_path, monkeypatch):
    bad = tmp_path / "not_a_db.db"
    bad.write_bytes(b"this is not a sqlite file at all" * 100)
    monkeypatch.setattr(kb_store, "PATH", bad)
    import pytest
    with pytest.raises(kb_store.KBError):
        kb_store.panel_facts(include_private=True)
