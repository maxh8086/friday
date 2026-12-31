"""Counting what you ask about (M5b, Task 4). The database is in a temporary folder (conftest). Made-up names only:
no model, no Google, no Claude."""

import kb_store
import kb_summaries

NOW = 1_800_000_000.0
DAY = 86400


def _thing(name, kind="Person", private=0):
    with kb_store._db() as conn:
        conn.execute("INSERT INTO thing (type, name, status, private, source_kind, source_ref, created_at) "
                     "VALUES (?, ?, 'confirmed', ?, 'said', '', ?)", (kind, name, private, NOW))
        return conn.execute("SELECT id FROM thing WHERE name = ? AND type = ?", (name, kind)).fetchone()[0]


def _asked(tid):
    with kb_store._db() as conn:
        row = conn.execute("SELECT COALESCE(SUM(count), 0) FROM daily_count WHERE what = 'asked' AND thing_id = ?",
                           (tid,)).fetchone()
    return row[0]


def test_named_thing_counted_once_per_request():
    ravi = _thing("Ravi Kumar")
    assert kb_store.count_asked("tell me about Ravi Kumar, and Ravi Kumar again", NOW) == 1
    assert _asked(ravi) == 1
    assert kb_store.count_asked("what about Ravi Kumar?", NOW + 60) == 1
    assert _asked(ravi) == 2


def test_whole_words_only():
    _thing("Ravi")
    assert kb_store.count_asked("what about Ravinder", NOW) == 0


def test_you_and_events_are_not_counted():
    you = _thing("You")
    event = _thing("Diwali dinner", kind="Event")
    assert kb_store.count_asked("what about you and Diwali dinner", NOW) == 0
    assert _asked(you) == 0 and _asked(event) == 0


def test_reply_text_is_not_counted():
    # Friday's replies never reach count_asked: the caller passes only the user's own request.
    ravi = _thing("Ravi Kumar")
    assert kb_store.count_asked("", NOW) == 0
    assert _asked(ravi) == 0


def test_secret_or_portfolio_turn_is_not_counted():
    _thing("Ravi Kumar")
    assert kb_summaries.should_count("what about Ravi Kumar", secret=False, portfolio=False, medicine=False)
    assert not kb_summaries.should_count("what about Ravi Kumar", secret=True, portfolio=False, medicine=False)
    assert not kb_summaries.should_count("Ravi Kumar shares", secret=False, portfolio=True, medicine=False)
    assert not kb_summaries.should_count("Ravi Kumar dose", secret=False, portfolio=False, medicine=True)
    assert not kb_summaries.should_count("   ", secret=False, portfolio=False, medicine=False)


def test_forget_removes_asked_counts():
    ravi = _thing("Ravi Kumar")
    other = _thing("Asha")
    with kb_store._db() as conn:
        conn.execute("INSERT INTO link (src, rel, dst, note, status, private, source_kind, source_ref, created_at) "
                     "VALUES (?, 'likes', ?, 'cricket', 'confirmed', 0, 'said', '', ?)", (ravi, other, NOW))
        fact = conn.execute("SELECT id FROM link WHERE src = ?", (ravi,)).fetchone()[0]
    kb_store.count_asked("Ravi Kumar and Asha", NOW)
    assert _asked(ravi) == 1 and _asked(other) == 1
    kb_store.forget([fact])
    assert _asked(ravi) == 0
