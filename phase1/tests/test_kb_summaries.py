"""Counting what you ask about (M5b, Task 4). The database is in a temporary folder (conftest). Made-up names only:
no model, no Google, no Claude."""

import time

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


# ---------------------------------------------------------------------------
# Summaries (Task 5)
# ---------------------------------------------------------------------------
def _day_ago(days):
    return kb_store._day(NOW - days * DAY)


def _count(day, what, n, thing=None, sender=None, category=None):
    with kb_store._db() as conn:
        conn.execute("INSERT INTO daily_count (day, what, category, sender_id, thing_id, count) "
                     "VALUES (?, ?, ?, ?, ?, ?)", (day, what, category, sender, thing, n))


def _sender(address, name):
    with kb_store._db() as conn:
        conn.execute("INSERT INTO mail_sender (address, name, thing_id) VALUES (?, ?, NULL)", (address, name))
        return conn.execute("SELECT id FROM mail_sender WHERE address = ?", (address,)).fetchone()[0]


def _since(days_ago):
    kb_store.meta_set("counting_since", _day_ago(days_ago))


def _rows(table):
    with kb_store._db() as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_periods_count_from_daily_rows():
    _since(400)
    ravi = _thing("Ravi Kumar")
    meet = _thing("Asha")
    sender = _sender("deals@acme.example", "Acme Deals")
    _count(_day_ago(2), "trash", 5, sender=sender)
    _count(_day_ago(3), "read", 4, sender=sender)
    _count(_day_ago(3), "archive", 2, sender=sender)
    _count(_day_ago(2), "meeting", 3, thing=meet)
    _count(_day_ago(1), "asked", 2, thing=ravi)
    _count(_day_ago(20), "trash", 100, sender=sender)   # outside 7 days, inside 30
    week = kb_summaries.build(7, NOW)
    assert week["mail"]["trash"] == 5 and week["mail"]["read"] == 4 and week["mail"]["archive"] == 2
    assert week["mail"]["top"][0]["name"] == "Acme Deals"
    assert week["meetings"]["count"] == 3 and week["meetings"]["with"] == ["Asha"]
    assert week["asked"] == ["Ravi Kumar"]
    assert kb_summaries.build(30, NOW)["mail"]["trash"] == 105


def test_previous_period_compared_only_when_there():
    _since(400)
    _count(_day_ago(10), "trash", 7)                  # in the previous 7 days (8 to 14 ago)
    _count(_day_ago(2), "trash", 3)
    assert kb_summaries.build(7, NOW)["before"]["trash"] == 7
    _since(10)                                        # counting began 10 days ago: the previous 7 days are not covered
    assert kb_summaries.build(7, NOW)["before"] is None


def test_incomplete_period_says_so():
    _since(3)
    data = kb_summaries.build(30, NOW)
    assert data["complete"] is False and data["state"] == "since"
    assert data["since"] == _day_ago(3)
    assert "not the full 30 days" in kb_summaries.text(data, hindi=False)
    _since(365)
    assert kb_summaries.build(30, NOW)["complete"] is True


def test_monthly_copy_saved_once():
    _since(400)
    kb_summaries.recompute(NOW)
    month = kb_store._day(NOW)[:7]
    with kb_store._db() as conn:
        first = conn.execute("SELECT made_at FROM summary WHERE days = 7 AND month = ?", (month,)).fetchone()[0]
    kb_summaries.recompute(NOW + 3600)
    with kb_store._db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM summary WHERE days = 7 AND month = ?", (month,)).fetchone()[0] == 1
        assert conn.execute("SELECT made_at FROM summary WHERE days = 7 AND month = ?", (month,)).fetchone()[0] == first
        assert conn.execute("SELECT COUNT(*) FROM summary WHERE days = 7 AND month = ''").fetchone()[0] == 1
    assert kb_summaries.due(NOW + 3600) is False
    assert kb_summaries.due(NOW + 24 * 3600) is True


def test_forgotten_sender_leaves_summaries():
    _since(400)
    sid = _sender("deals@acme.example", "Acme Deals")
    keep = _sender("news@other.example", "Other News")
    _count(_day_ago(2), "trash", 5, sender=sid)
    _count(_day_ago(2), "trash", 1, sender=keep)
    kb_summaries.recompute(NOW)
    assert "Acme Deals" in kb_summaries.text(kb_summaries.build(7, NOW), hindi=False)
    kb_store.forget_senders([sid])
    assert all("Acme Deals" not in row for row in _summary_text())
    kb_summaries.recompute(NOW)
    assert all("Acme Deals" not in row for row in _summary_text())
    assert "Other News" in kb_summaries.text(kb_summaries.build(7, NOW), hindi=False)


def _summary_text():
    with kb_store._db() as conn:
        return [row[0] for row in conn.execute("SELECT data FROM summary")]


def test_locked_gate_says_nothing():
    _since(400)
    _count(_day_ago(2), "trash", 5, sender=_sender("deals@acme.example", "Acme Deals"))
    locked = kb_summaries.spoken(7, NOW, hindi=False, gate_open=False)
    assert "Acme" not in locked and "5" not in locked
    assert kb_summaries.spoken(7, NOW, hindi=False, gate_open=True) != locked
    assert "Acme" not in kb_summaries.spoken(7, NOW, hindi=True, gate_open=False)


def test_ask_memory_never_returns_a_summary():
    _since(400)
    _count(_day_ago(2), "asked", 2, thing=_thing("Ravi Kumar"))
    before = (_rows("search_text"), _rows("link"), _rows("thing"))
    kb_summaries.recompute(NOW)
    assert (_rows("search_text"), _rows("link"), _rows("thing")) == before


def test_phrases_en_hinglish_hindi():
    assert kb_summaries.request_days("What did I do this week?") == 7
    assert kb_summaries.request_days("what did I do this month") == 30
    assert kb_summaries.request_days("my habits for the last 30 days") == 30
    assert kb_summaries.request_days("show my habits for the last 90 days") == 90
    assert kb_summaries.request_days("meri aadatein pichle 180 din ki batao") == 180
    assert kb_summaries.request_days("is saal ki aadat batao") == 365
    assert kb_summaries.request_days("पिछले 30 दिन की आदतें बताओ") == 30
    assert kb_summaries.request_days("इस हफ़्ते क्या किया") == 7
    assert kb_summaries.is_hindi("पिछले 30 दिन की आदतें बताओ")
    assert kb_summaries.request_days("my habits for the last 10 days") is None


def test_task_and_study_requests_not_captured():
    assert kb_summaries.request_days("summarise this week's study") is None
    assert kb_summaries.request_days("what did I do on the project task") is None
    assert kb_summaries.request_days("what did I do this week on the project task") is None
    assert kb_summaries.request_days("summarise my study habits for 30 days") is None


def test_module_imports_no_model():
    from pathlib import Path
    source = (Path(kb_summaries.__file__)).read_text(encoding="utf-8")
    for name in ("local_chat", "llama", "brain", "chatgpt", "ollama", "gemma", "claude", "llm"):
        assert f"import {name}" not in source and f"from {name}" not in source


def test_spoken_text_is_short_english_and_hindi():
    _since(400)
    _count(_day_ago(2), "trash", 5, sender=_sender("deals@acme.example", "Acme Deals"))
    english = kb_summaries.spoken(7, NOW, hindi=False, gate_open=True)
    hindi = kb_summaries.spoken(7, NOW, hindi=True, gate_open=True)
    assert "Acme Deals" in english and "Acme Deals" in hindi
    assert 1 <= english.count(".") <= 6 and 1 <= hindi.count("।") + hindi.count(".") <= 6
    assert kb_summaries.text(kb_summaries.build(7, NOW), hindi=True) != english


# ---------------------------------------------------------------------------
# Review fixes: received and categories, plurals, the counting start of old databases
# ---------------------------------------------------------------------------
def test_received_and_categories_are_counted():
    sender = _sender("deals@acme.example", "Acme Deals")
    _count(_day_ago(2), "received", 4, sender=sender, category="promotions")
    _count(_day_ago(2), "read", 1, sender=sender, category="promotions")
    _count(_day_ago(3), "received", 2, sender=sender, category="updates")
    data = kb_summaries.build(7, NOW)
    assert data["mail"]["received"] == 6 and data["mail"]["read"] == 1
    assert data["mail"]["by_category"]["promotions"] == {"received": 4, "read": 1, "trash": 0, "archive": 0}
    assert data["mail"]["by_category"]["updates"] == {"received": 2, "read": 0, "trash": 0, "archive": 0}


def test_text_mentions_received_and_the_top_category():
    _since(400)
    sender = _sender("deals@acme.example", "Acme Deals")
    _count(_day_ago(2), "received", 4, sender=sender, category="promotions")
    _count(_day_ago(3), "received", 2, sender=sender, category="updates")
    data = kb_summaries.build(7, NOW)
    english = kb_summaries.text(data, hindi=False)
    hindi = kb_summaries.text(data, hindi=True)
    assert "6 mails" in english and "promotions" in english
    assert "promotions" in hindi and "6" in hindi


def test_one_mail_and_one_meeting_are_singular():
    _since(400)
    sender = _sender("deals@acme.example", "Acme Deals")
    _count(_day_ago(2), "received", 1, sender=sender, category="promotions")
    _count(_day_ago(2), "meeting", 1, thing=_thing("Asha"))
    english = kb_summaries.text(kb_summaries.build(7, NOW), hindi=False)
    assert "1 mail " in english and "1 meeting" in english
    assert "1 mails" not in english and "1 meetings" not in english


def test_counting_since_is_set_from_old_counts_only_when_missing():
    sender = _sender("deals@acme.example", "Acme Deals")
    _count(_day_ago(30), "received", 2, sender=sender, category="promotions")
    kb_store.meta_delete("counting_since")
    kb_store._open().close()
    assert kb_store.counting_since() == _day_ago(30)
    _count(_day_ago(60), "trash", 1, sender=sender, category="promotions")   # older, but the start is already set
    kb_store._open().close()
    assert kb_store.counting_since() == _day_ago(30)


def test_counting_since_is_today_when_there_are_no_counts():
    kb_store.meta_delete("counting_since")
    kb_store._open().close()
    assert kb_store.counting_since() == kb_store._day(time.time())
