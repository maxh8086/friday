"""kb_store: private storage for browsing topics, and the browsing facts kept out of ask_memory. Made-up data only."""

import kb_mcp
import kb_store

T0 = 1_767_000_000.0   # a fixed time, so no test depends on the clock
DAY = 86400


def parsed(subject, link, obj, s_type="Person", o_type="Topic"):
    return {
        "subject": {"name": subject, "type": s_type, "other_names": []},
        "link": link,
        "object": {"name": obj, "type": o_type, "other_names": []},
    }


def test_browsing_fact_is_private_even_when_private_false():
    assert kb_store.PRIVATE_SOURCES == ("mail", "calendar", "browsing")
    fact = kb_store.remember(parsed("Kavya", "reads_about", "Python decorators"),
                             "Kavya reads about Python decorators.", source_kind="browsing",
                             source_ref="example.org", now=T0, private=False)
    assert fact.private is True
    assert fact.source_kind == "browsing"


def test_ask_memory_never_returns_browsing_fact():
    assert kb_mcp.PRIVATE_KINDS == kb_store.PRIVATE_SOURCES
    fact = kb_store.remember(parsed("Kavya", "reads_about", "Python decorators"),
                             "Kavya reads about Python decorators.", source_kind="browsing", now=T0)
    assert kb_mcp._open(fact) is False
    assert kb_store.search("Python decorators", open_only=True) == []
    assert kb_store.facts_about(kb_store.find_things("Kavya")[0], open_only=True) == []


def test_counts_and_days_add_up():
    first = kb_store.browse_count("Python", [T0, T0 + 60, T0 + 2 * DAY])
    assert isinstance(first, kb_store.Topic)
    assert first.name == "Python"
    assert first.visits == 3
    assert first.state == "counting"
    assert first.fact_id is None and first.asked_day is None
    assert len(first.days.split(",")) == 2            # two distinct local dates

    second = kb_store.browse_count("python", [T0 + 3 * DAY, T0 + 3 * DAY + 5])   # same name, other case
    assert second.visits == 5
    days = second.days.split(",")
    assert days == sorted(set(days))                  # distinct and sorted
    assert len(days) == 3
    assert second.last_at == T0 + 3 * DAY + 5
    assert [t.name for t in kb_store.browse_topics()] == ["Python"]


def test_browse_set_keeps_fact_and_day_unless_given():
    kb_store.browse_count("Rust", [T0])
    kb_store.browse_set("Rust", "waiting", asked_day="2027-01-01")
    kb_store.browse_set("rust", "known", fact_id=7)
    topic = kb_store.browse_topics(state="known")[0]
    assert topic.name == "Rust"
    assert topic.fact_id == 7
    assert topic.asked_day == "2027-01-01"
    assert kb_store.browse_topics(state="waiting") == []


def test_forget_browsing_removes_facts_things_vectors_and_rows_only_for_browsing():
    kb_store.remember(parsed("Kavya", "reads_about", "Python decorators"),
                      "Kavya reads about Python decorators.", source_kind="browsing", now=T0)
    kb_store.remember(parsed("Kavya", "uses", "Python"), "Kavya uses Python.", now=T0 + 1)
    kb_store.remember(parsed("Kavya", "studies", "Rust"), "Kavya studies Rust.", source_kind="browsing", now=T0 + 2)
    with kb_store._db() as conn:
        browsing_ids = [r[0] for r in conn.execute("SELECT id FROM link WHERE source_kind = 'browsing'")]
        for lid in browsing_ids:
            conn.execute("INSERT INTO search_vec (link_id, vec, private) VALUES (?, ?, 1)", (lid, b"\x00" * 8))
    kb_store.browse_count("Python decorators", [T0])
    kb_store.browse_count("Rust", [T0])

    removed = kb_store.forget_browsing()

    assert removed == 2
    assert kb_store.browse_topics() == []
    with kb_store._db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM link WHERE source_kind = 'browsing'").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM search_vec WHERE link_id IN (%s)"
                            % ",".join("?" * len(browsing_ids)), browsing_ids).fetchone()[0] == 0
        names = {r[0] for r in conn.execute("SELECT name FROM thing")}
    assert "Python" in names                          # used by the said fact, so it stays
    assert "Python decorators" not in names           # used only by browsing, so it goes
    assert [f.note for f in kb_store.search("Python")] == ["Kavya uses Python."]


def test_users_own_sentence_survives_forget_browsing():
    sentence = "Kavya reads about Python decorators."
    browsed = kb_store.remember(parsed("Kavya", "reads_about", "Python decorators"), sentence,
                                source_kind="browsing", now=T0)
    own = kb_store.remember(parsed("Kavya", "reads_about", "Python decorators"), sentence, now=T0 + 1)
    assert own.id != browsed.id                       # saying it yourself makes your own fact
    assert own.source_kind == "said"
    assert own.private is False

    assert kb_store.forget_browsing() == 1
    survivor = kb_store.get(own.id)
    assert survivor == own
    assert kb_store.get(browsed.id) is None
    assert kb_mcp._open(survivor) is True
