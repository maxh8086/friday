"""The announcements already seen: kept encrypted, told once across reloads, pruned after ten days, and a damaged file
is left alone. Made-up companies only. DPAPI is replaced by a reversible XOR; nothing touches the real data folder."""

from datetime import datetime, timedelta, timezone

import pytest

import google_auth
import news_store

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2027, 1, 1, 18, 30, tzinfo=IST)
ENTRY = {"symbol": "NSE:EXAMPLE", "name": "Example Industries Limited", "source": "nse",
         "category": "Dividend", "level": "now", "line": "Example Industries Limited: Dividend.",
         "link": "https://nsearchives.nseindia.com/corporate/EXAMPLE_x.pdf", "at": "2027-01-01T07:34:15+05:30"}


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(news_store, "FILE", tmp_path / "news.bin")
    monkeypatch.setattr(google_auth, "protect", lambda raw: bytes(b ^ 0x5A for b in raw))
    monkeypatch.setattr(google_auth, "unprotect", lambda raw: bytes(b ^ 0x5A for b in raw))
    return news_store


def test_seen_key_is_not_added_twice_after_reload(store):
    state = store.load()
    assert store.add(state, "key-1", ENTRY, NOW) is True
    store.save(state)
    assert b"Example Industries" not in store.FILE.read_bytes()

    reloaded = store.load()
    assert store.add(reloaded, "key-1", ENTRY, NOW) is False
    assert len(reloaded["items"]) == 1
    assert reloaded["items"][0] == ENTRY


def test_new_store_has_empty_parts(store):
    state = store.load()
    assert state == {"seen": {}, "items": [], "done": {"evening": "", "morning": "", "weekly": ""},
                     "failed": {}, "told_failed": ""}


def test_prune_ten_days(store):
    state = store.load()
    old = NOW - timedelta(days=11)
    recent = NOW - timedelta(days=9)
    old_entry = dict(ENTRY, at=old.isoformat())
    recent_entry = dict(ENTRY, symbol="BOM:599999", at=recent.isoformat())
    store.add(state, "old", old_entry, old)
    store.add(state, "recent", recent_entry, recent)

    store.prune(state, NOW)

    assert set(state["seen"]) == {"recent"}
    assert state["items"] == [recent_entry]


def test_damaged_file_is_left(store):
    store.FILE.write_bytes(b"junk")
    with pytest.raises(store.StoreError):
        store.load()
    assert store.FILE.read_bytes() == b"junk"


def test_wrong_shape_is_left_too(store):
    store.FILE.write_bytes(bytes(b ^ 0x5A for b in b'["not", "a", "store"]'))
    with pytest.raises(store.StoreError):
        store.load()
    assert store.FILE.read_bytes() == bytes(b ^ 0x5A for b in b'["not", "a", "store"]')
