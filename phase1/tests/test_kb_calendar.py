"""Calendar facts in the memory store (M6): people, meetings, changes, forgetting and pruning.
Made-up names and example.com addresses only."""

import sqlite3
import time

import kb_store

DAY = 86400
RAVI = "ravi@example.com"
PRIYA = "priya@example.com"


def at(year, month, day, hour=10, minute=0):
    """A local time, so the tests do not depend on the time zone."""
    return time.mktime((year, month, day, hour, minute, 0, 0, 0, -1))


START = at(2027, 2, 25)
END = at(2027, 4, 30)
NOW = at(2027, 2, 20)
MAR4, MAR4_END = at(2027, 3, 4), at(2027, 3, 4, 11)


def parsed(subject, link, obj, s_type="Person", o_type="Project"):
    return {"subject": {"name": subject, "type": s_type, "other_names": []}, "link": link,
            "object": {"name": obj, "type": o_type, "other_names": []}}


def g(address, name="", me=False):
    return {"address": address, "name": name, "me": me}


def ev(key, title, starts, ends, people=()):
    return {"key": key, "title": title, "starts": starts, "ends": ends, "people": list(people)}


def sync(events, now=NOW, start=START, end=END):
    kb_store.apply_calendar(events, start, end, now)


def sql(query, *args):
    conn = sqlite3.connect(kb_store.PATH)
    try:
        return conn.execute(query, args).fetchall()
    finally:
        conn.close()


def cal_links(rel=None):
    """Current calendar links: (id, rel, src, dst, note, source_ref)."""
    rows = sql("SELECT id, rel, src, dst, note, source_ref FROM link "
               "WHERE source_kind = 'calendar' AND ended_at IS NULL ORDER BY id")
    return [r for r in rows if rel is None or r[1] == rel]


def person(address):
    rows = sql("SELECT a.thing_id FROM alias a JOIN thing t ON t.id = a.thing_id "
               "WHERE a.text = ? AND a.status = 'confirmed' AND t.type = 'Person'", address)
    return rows[0][0] if rows else None


def meetings(thing_id):
    return sql("SELECT COALESCE(SUM(count), 0) FROM daily_count WHERE what = 'meeting' AND thing_id = ?",
               thing_id)[0][0]


def test_same_name_two_addresses_two_people():
    sync([ev("k-same", "Budget call", MAR4, MAR4_END, [g("a@example.com", "Ravi Kumar"), g("b@example.com", "Ravi Kumar")])])
    first, second = person("a@example.com"), person("b@example.com")
    assert first is not None and second is not None and first != second
    assert sorted(r[4] for r in cal_links("attends")) == [
        "Ravi Kumar attends Budget call on 4 March 2027.", "Ravi Kumar attends Budget call on 4 March 2027."]
    # the second Ravi is only suggested as the first one's alias, never merged into it
    assert sql("SELECT thing_id FROM alias WHERE text = 'b@example.com' AND status = 'suggested'") == [(first,)]


def test_guest_without_name_uses_the_address():
    sync([ev("k-noname", "Budget call", MAR4, MAR4_END, [g("c@example.com", "")])])
    assert [r[4] for r in cal_links("attends")] == ["c@example.com attends Budget call on 4 March 2027."]
    thing = person("c@example.com")
    assert sql("SELECT name FROM thing WHERE id = ?", thing) == [("c@example.com",)]


def test_moved_meeting_ends_the_old_fact():
    sync([ev("k-move", "Planning", MAR4, MAR4_END, [g(RAVI, "Ravi")])])
    old_id = cal_links("attends")[0][0]
    sync([ev("k-move", "Planning", at(2027, 3, 11), at(2027, 3, 11, 11), [g(RAVI, "Ravi")])], now=NOW + DAY)
    notes = [r[4] for r in cal_links("attends")]
    assert notes == ["Ravi attends Planning on 11 March 2027."]
    assert sql("SELECT ended_at FROM link WHERE id = ?", old_id)[0][0] is not None
    assert sql("SELECT COUNT(*) FROM search_text WHERE link_id = ?", old_id)[0][0] == 0


def test_weekly_series_has_one_fact():
    def series(starts, ends):
        return [ev("weekly-1", "Weekly sync", starts, ends, [g(RAVI, "Ravi")])]

    sync(series(at(2027, 3, 2), at(2027, 3, 2, 11)), now=at(2027, 3, 1))
    assert len(cal_links("attends")) == 1
    sync(series(at(2027, 3, 9), at(2027, 3, 9, 11)), now=at(2027, 3, 2, 12))
    assert len(cal_links("attends")) == 1
    sync(series(at(2027, 3, 16), at(2027, 3, 16, 11)), now=at(2027, 3, 9, 12))
    assert [r[4] for r in cal_links("attends")] == ["Ravi attends Weekly sync on 16 March 2027."]


def test_weekly_meeting_is_counted_once_a_week():
    def series(day):
        return [ev("weekly-2", "Weekly sync", at(2027, 3, day), at(2027, 3, day, 11), [g(RAVI, "Ravi")])]

    sync(series(2), now=at(2027, 3, 1))
    sync(series(9), now=at(2027, 3, 2, 12))      # the 2 March meeting has ended: counted once
    sync(series(16), now=at(2027, 3, 9, 12))     # the 9 March meeting has ended: counted once more
    sync(series(16), now=at(2027, 3, 9, 12))     # the same sync again counts nothing new
    assert meetings(person(RAVI)) == 2


def test_forgotten_calendar_fact_stays_forgotten():
    planning = ev("k-forget", "Planning", MAR4, MAR4_END, [g(RAVI, "Ravi")])
    sync([planning])
    kb_store.forget([cal_links("attends")[0][0]])
    sync([planning])
    assert cal_links("attends") == []
    assert person(RAVI) is None


def test_correcting_a_calendar_fact_keeps_it_from_coming_back():
    planning = ev("k-fix", "Planning", MAR4, MAR4_END, [g(RAVI, "Ravi")])
    sync([planning])
    link_id = cal_links("attends")[0][0]
    kb_store.replace(link_id, parsed("Ravi", "works_on", "Lantern app"), "Ravi works on the Lantern app.")
    sync([planning])
    assert cal_links("attends") == []


def test_suggested_alias_is_never_matched():
    kb_store.remember(parsed("Ravi", "likes", "tea", o_type="Topic"), "Ravi likes tea.", now=NOW)
    ravi_old = kb_store.find_things("Ravi")[0]
    sync([ev("k-sugg", "Standup", MAR4, MAR4_END, [g("r2@example.com", "Ravi Patel")])])
    assert sql("SELECT thing_id FROM alias WHERE text = 'r2@example.com' AND status = 'suggested'") == [(ravi_old,)]
    found = kb_store.find_things("r2@example.com")
    assert ravi_old not in found
    assert found == [person("r2@example.com")]


def test_saying_it_yourself_makes_an_open_fact():
    sync([ev("k-own", "Design review", MAR4, MAR4_END, [g(RAVI, "Ravi")])])
    calendar_link = cal_links("attends")[0][0]
    fact = kb_store.remember(parsed("Ravi", "attends", "Design review", o_type="Event"),
                             "Ravi attends Design review on 4 March 2027.", now=NOW)
    assert fact.id != calendar_link
    assert fact.source_kind == "said" and fact.private is False
    assert kb_store.find_things("Ravi", open_only=True) != []
    assert [f.id for f in kb_store.search("Design", open_only=True)] == [fact.id]


def test_every_calendar_row_is_private():
    sync([ev("k-priv", "Budget call", MAR4, MAR4_END, [g(RAVI, "Ravi Kumar")])])
    assert kb_store.search("Budget", open_only=True) == []
    assert kb_store.find_things("Budget call", open_only=True) == []
    assert kb_store.find_things("Ravi Kumar", open_only=True) == []
    assert kb_store.facts_about(person(RAVI), open_only=True) == []
    assert sql("SELECT COUNT(*) FROM link WHERE source_kind = 'calendar' AND private = 0")[0][0] == 0
    assert sql("SELECT COUNT(*) FROM thing WHERE source_kind = 'calendar' AND private = 0")[0][0] == 0
    assert sql("SELECT COUNT(*) FROM search_text s JOIN link l ON l.id = s.link_id "
               "WHERE l.source_kind = 'calendar' AND s.private = 0")[0][0] == 0


def test_me_guest_is_never_stored():
    sync([ev("k-me", "Solo focus", MAR4, MAR4_END, [g("me@example.com", "Me", me=True)])])
    assert cal_links() == []
    assert sql("SELECT COUNT(*) FROM thing WHERE type = 'Event'")[0][0] == 0
    assert sql("SELECT COUNT(*) FROM calendar_item")[0][0] == 0
    assert person("me@example.com") is None


def test_over_twenty_guests_gets_no_person_links():
    guests = [g(f"guest{i}@example.com", f"Guest {i}") for i in range(21)]
    sync([ev("k-big", "All hands", MAR4, MAR4_END, guests)])
    assert cal_links() == []
    sync([ev("k-big", "All hands", MAR4, MAR4_END, guests[:20])])
    assert len(cal_links("attends")) == 20


def test_project_named_in_the_title_links_the_event_to_it():
    kb_store.remember(parsed("Priya", "works_on", "Lantern app"), "Priya works on the Lantern app.", now=NOW)
    sync([ev("k-proj", "Lantern app review", MAR4, MAR4_END, [])])
    assert [r[4] for r in cal_links("about")] == ["Lantern app review on 4 March 2027 is about Lantern app."]
    sync([ev("k-proj", "Budget review", MAR4, MAR4_END, [])])
    assert cal_links("about") == []


def test_future_item_missing_from_the_window_is_ended_and_past_stays():
    sync([ev("k-future", "Offsite", at(2027, 3, 20), at(2027, 3, 20, 17), [g(RAVI, "Ravi")]),
          ev("k-past", "Standup", at(2027, 3, 2), at(2027, 3, 2, 10, 30), [g(PRIYA, "Priya")])], now=at(2027, 3, 1))
    sync([], now=at(2027, 3, 3), start=at(2027, 3, 3))      # the window starts after the standup ended
    assert [r for r in cal_links() if "Offsite" in r[4]] == []
    assert [r[4] for r in cal_links("attends")] == ["Priya attends Standup on 2 March 2027."]
    assert sql("SELECT key FROM calendar_item") == [("k-past",)]


def test_meeting_cancelled_after_it_started_is_ended_and_not_counted():
    sync([ev("k-cx", "Standup", at(2027, 3, 2), at(2027, 3, 2, 10, 30), [g(PRIYA, "Priya")])], now=at(2027, 3, 1))
    sync([], now=at(2027, 3, 3))
    assert cal_links() == []
    assert sql("SELECT COUNT(*) FROM calendar_item")[0][0] == 0
    assert meetings(person(PRIYA)) == 0


def test_forgetting_a_moved_meeting_removes_its_old_wording_too():
    sync([ev("k-mv", "Planning", MAR4, MAR4_END, [g(RAVI, "Ravi")])], now=NOW)
    sync([ev("k-mv", "Planning", at(2027, 3, 11), at(2027, 3, 11, 11), [g(RAVI, "Ravi")])], now=NOW + DAY)
    kb_store.forget([cal_links("attends")[0][0]])
    assert sql("SELECT COUNT(*) FROM link WHERE note LIKE '%Ravi%'")[0][0] == 0
    assert sql("SELECT COUNT(*) FROM search_text WHERE body LIKE '%Ravi%'")[0][0] == 0
    assert person(RAVI) is None


def test_guest_without_a_counted_meeting_is_pruned_after_ninety_days():
    window = {"start": at(2026, 5, 1), "end": at(2026, 7, 1)}
    both = [g(RAVI, "Ravi"), g(PRIYA, "Priya")]
    sync([ev("k-orph", "Retro", at(2026, 6, 1, 10), at(2026, 6, 1, 11), both)], now=at(2026, 5, 30), **window)
    sync([ev("k-orph", "Retro", at(2026, 6, 1, 10), at(2026, 6, 1, 11), [g(PRIYA, "Priya")])],
         now=at(2026, 5, 31), **window)
    sync([], now=at(2026, 12, 1), start=at(2026, 11, 1), end=at(2026, 12, 31))
    assert person(RAVI) is None
    assert person(PRIYA) is not None
    assert meetings(person(PRIYA)) == 1


def test_removed_guest_ends_only_that_guest_and_same_fact_keeps_its_link():
    sync([ev("k-two", "Planning", MAR4, MAR4_END, [g(RAVI, "Ravi"), g(PRIYA, "Priya")])])
    ravi_link = [r[0] for r in cal_links("attends") if r[5].endswith(RAVI)][0]
    sync([ev("k-two", "Planning", MAR4, MAR4_END, [g(RAVI, "Ravi"), g(PRIYA, "Priya")])])
    assert [r[0] for r in cal_links("attends") if r[5].endswith(RAVI)] == [ravi_link]
    sync([ev("k-two", "Planning", MAR4, MAR4_END, [g(RAVI, "Ravi")])])
    assert [r[0] for r in cal_links("attends")] == [ravi_link]


def test_renamed_title_renames_the_event_thing():
    sync([ev("k-name", "Planning", MAR4, MAR4_END, [g(RAVI, "Ravi")])])
    sync([ev("k-name", "Planning v2", MAR4, MAR4_END, [g(RAVI, "Ravi")])])
    assert sql("SELECT name FROM thing WHERE type = 'Event' AND source_ref = 'cal:k-name'") == [("Planning v2",)]
    assert [r[4] for r in cal_links("attends")] == ["Ravi attends Planning v2 on 4 March 2027."]


def test_facts_go_ninety_days_after_the_event():
    old = at(2026, 6, 1)
    sync([ev("k-old", "Retro", old, old + 3600, [g(RAVI, "Ravi")])],
         now=at(2026, 5, 30), start=at(2026, 5, 1), end=at(2026, 7, 1))
    assert len(cal_links()) == 1
    sync([], now=at(2026, 12, 1), start=at(2026, 11, 1), end=at(2026, 12, 31))
    assert cal_links() == []
    assert sql("SELECT COUNT(*) FROM calendar_item")[0][0] == 0
    assert sql("SELECT COUNT(*) FROM thing WHERE type = 'Event'")[0][0] == 0
    assert person(RAVI) is not None           # people stay; their meeting counts are kept 13 months


# ---------------------------------------------------------------------------
# The sync (kb_calendar): one read a day, never raises, never logs a title or a name
# ---------------------------------------------------------------------------
import logging  # noqa: E402

import pytest  # noqa: E402

import calendar_read  # noqa: E402
import google_auth  # noqa: E402
import kb_calendar  # noqa: E402
import settings  # noqa: E402
from datetime import datetime, timedelta  # noqa: E402

SECRET_TITLE = "Confidential Lantern review"
SECRET_GUEST = "Quill Harbour"


def connected(monkeypatch, events=None, error=None):
    """Google is connected and between() answers the given events (or raises error). Returns the calls it got."""
    calls = []
    monkeypatch.setattr(google_auth, "status", lambda: "connected")

    def between(start, end, now=None):
        calls.append((start, end))
        if error is not None:
            raise error
        return list(events or [])
    monkeypatch.setattr(calendar_read, "between", between)
    return calls


def calendar_events_count():
    return sql("SELECT COUNT(*) FROM thing WHERE type = 'Event' AND source_kind = 'calendar'")[0][0]


def test_sync_stores_the_read_and_records_the_time(monkeypatch):
    connected(monkeypatch, [ev("k1", "Ravi review", MAR4, MAR4_END, [g(RAVI, "Ravi")])])
    assert kb_calendar.sync(now=NOW) is True
    assert calendar_events_count() == 1
    assert kb_store.meta_get("calendar_synced_at") is not None


def test_the_read_covers_7_days_back_and_30_ahead(monkeypatch):
    calls = connected(monkeypatch, [])
    kb_calendar.sync(now=NOW)
    start, end = calls[0]
    assert end - start == timedelta(days=37)
    assert datetime.fromtimestamp(NOW) - start == timedelta(days=7)


def test_failed_read_changes_nothing(monkeypatch):
    connected(monkeypatch, [ev("k1", "Ravi review", MAR4, MAR4_END, [g(RAVI, "Ravi")])])
    assert kb_calendar.sync(now=NOW) is True
    before_items = sql("SELECT key, starts, ends FROM calendar_item ORDER BY key")
    before_links = cal_links()
    connected(monkeypatch, error=google_auth.GoogleError("Google said no."))
    assert kb_calendar.sync(now=NOW + 60) is False
    assert sql("SELECT key, starts, ends FROM calendar_item ORDER BY key") == before_items
    assert cal_links() == before_links
    assert calendar_events_count() == 1


def test_sync_logs_no_title_or_name(monkeypatch, caplog):
    connected(monkeypatch, error=ValueError(f"{SECRET_TITLE} with {SECRET_GUEST}"))
    caplog.set_level(logging.DEBUG)
    assert kb_calendar.sync(now=NOW) is False
    assert "ValueError" in caplog.text
    assert SECRET_TITLE not in caplog.text and SECRET_GUEST not in caplog.text


def test_work_computer_reads_nothing(monkeypatch):
    monkeypatch.setattr(settings, "is_personal", lambda: False)
    calls = connected(monkeypatch, [ev("k1", "Ravi review", MAR4, MAR4_END, [g(RAVI, "Ravi")])])
    assert kb_calendar.sync(now=NOW) is None
    assert calls == []
    assert kb_store.meta_get("calendar_synced_at") is None


def test_not_connected_gives_none_and_reads_nothing(monkeypatch):
    calls = connected(monkeypatch, [])
    monkeypatch.setattr(google_auth, "status", lambda: "signed_out")
    assert kb_calendar.sync(now=NOW) is None
    assert calls == []


def test_a_sync_already_running_is_skipped(monkeypatch):
    calls = connected(monkeypatch, [])
    assert kb_calendar.LOCK.acquire(blocking=False)
    try:
        assert kb_calendar.sync(now=NOW) is None
    finally:
        kb_calendar.LOCK.release()
    assert calls == []


def test_due_after_23_hours(monkeypatch):
    assert kb_calendar.due(now=NOW) is True
    kb_store.meta_set("calendar_synced_at", repr(NOW))
    assert kb_calendar.due(now=NOW + 3600) is False
    assert kb_calendar.due(now=NOW + 24 * 3600) is True


def test_start_background_starts_at_most_once_in_five_minutes(monkeypatch):
    started = []
    monkeypatch.setattr(kb_calendar, "_spawn", lambda target: started.append(target))
    monkeypatch.setitem(kb_calendar.BACKGROUND, "at", None)
    assert kb_calendar.start_background(now=NOW) is True
    assert kb_calendar.start_background(now=NOW + 100) is False
    assert kb_calendar.start_background(now=NOW + 301) is True
    assert started == [kb_calendar.sync, kb_calendar.sync]
