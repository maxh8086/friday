"""
Tests for browsing_history.py. Every History file here is made up and lives in tmp_path. conftest.py points
USER_DATA and TMP at temporary folders, so the real Chrome folder is never opened.
"""

import json
import sqlite3

import pytest

import browsing_history
from browsing_history import HistoryError

BASE = 1_800_000_000.0          # a fixed epoch time for the made-up visits


def chrome_time(epoch):
    """Chrome stores visit times as microseconds since 1601-01-01."""
    return int((epoch + 11644473600) * 1_000_000)


def visit(url, title, when, transition=0, term=None, guid=""):
    return {"url": url, "title": title, "when": when, "transition": transition, "term": term, "guid": guid}


def write_history(profile, rows, root=None):
    """Writes a made-up browser History file for one profile, with the three tables the app reads."""
    folder = (root or browsing_history.USER_DATA) / profile
    folder.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(folder / "History")
    con.executescript(
        "CREATE TABLE urls(id INTEGER PRIMARY KEY, url TEXT, title TEXT);"
        "CREATE TABLE visits(id INTEGER PRIMARY KEY, url INTEGER, visit_time INTEGER, transition INTEGER,"
        " originator_cache_guid TEXT);"
        "CREATE TABLE keyword_search_terms(keyword_id INTEGER, url_id INTEGER, lower_term TEXT, term TEXT);"
    )
    for number, row in enumerate(rows, start=1):
        con.execute("INSERT INTO urls VALUES (?, ?, ?)", (number, row["url"], row["title"]))
        con.execute("INSERT INTO visits VALUES (?, ?, ?, ?, ?)",
                    (number, number, chrome_time(row["when"]), row["transition"], row["guid"]))
        if row["term"] is not None:
            con.execute("INSERT INTO keyword_search_terms VALUES (1, ?, ?, ?)",
                        (number, row["term"].lower(), row["term"]))
    con.commit()
    con.close()
    return folder / "History"


def leftover_copies():
    tmp = browsing_history.TMP
    return list(tmp.iterdir()) if tmp.exists() else []


def test_search_and_page_are_read_with_site_only():
    write_history("Default", [
        visit("https://www.google.com/search?q=cricket+scores", "cricket scores - Google Search",
              BASE + 1, term="cricket scores"),
        visit("https://en.wikipedia.org/wiki/Python_(programming_language)",
              "Python (programming language) - Wikipedia", BASE + 2),
    ])

    visits = browsing_history.read("Default", since=BASE)

    assert [v.kind for v in visits] == ["search", "page"]
    search, page = visits
    assert search.text == "cricket scores"
    assert search.site == "google.com"
    assert page.text == "Python (programming language) - Wikipedia"
    assert page.site == "en.wikipedia.org"
    for v in visits:
        assert "/" not in v.site and "?" not in v.site and "http" not in v.site
        assert "http" not in v.text and "?q=" not in v.text


def test_only_visits_after_since():
    write_history("Default", [
        visit("https://news.example.org/a", "Before", BASE - 10),
        visit("https://news.example.org/b", "After", BASE + 10),
    ])

    visits = browsing_history.read("Default", since=BASE)

    assert [v.text for v in visits] == ["After"]


def test_frames_reloads_and_synced_visits_left_out():
    write_history("Default", [
        visit("https://ads.example.org/frame", "Frame ad", BASE + 1, transition=3),
        visit("https://ads.example.org/embed", "Frame embed", BASE + 2, transition=4),
        visit("https://news.example.org/reload", "Reloaded", BASE + 3, transition=8),
        visit("https://news.example.org/synced", "Synced page", BASE + 4, guid="other-device-guid"),
        visit("chrome://settings/", "Settings", BASE + 5),
        visit("http://localhost:8000/x", "Local app", BASE + 6),
        visit("http://192.168.0.1/admin", "Router", BASE + 7),
        visit("https://news.example.org/link", "Link page", BASE + 8, transition=0),
        visit("https://news.example.org/typed", "Typed page", BASE + 9, transition=1),
    ])

    visits = browsing_history.read("Default", since=BASE)

    assert [v.text for v in visits] == ["Link page", "Typed page"]


def test_bank_health_signin_and_listed_sites_skipped():
    write_history("Default", [
        visit("https://bank.example.test/statement", "Bank statement", BASE + 1),
        visit("https://clinic.example.test/hours", "Clinic hours", BASE + 2),
        visit("https://accounts.example.test/home", "Welcome", BASE + 3),
        visit("https://mail.example.test/inbox", "Sign in to your account", BASE + 4),
        visit("https://shop.example-shop.test/item", "Shop item", BASE + 5),
        visit("https://example-shop.test/", "Shop home", BASE + 6),
        visit("https://recipes.example.test/rice", "Cooking rice", BASE + 7),
        visit("https://weather.example.test/", "Weather", BASE + 8),
    ])

    visits = browsing_history.read("Default", since=BASE, skip_sites=("example-shop.test",))

    assert [v.text for v in visits] == ["Cooking rice", "Weather"]


def test_sensitive_search_words_skipped_on_a_search_engine():
    write_history("Default", [
        visit("https://www.google.com/search?q=1", "cancer symptoms - Google Search", BASE + 1,
              term="cancer symptoms"),
        visit("https://www.bing.com/search?q=2", "bank loan rates - Bing", BASE + 2, term="bank loan rates"),
        visit("https://www.google.com/search?q=3", "cricket scores - Google Search", BASE + 3,
              term="cricket scores"),
        visit("https://www.google.com/search?q=4", "Sussex weather - Google Search", BASE + 4,
              term="Sussex weather"),
    ])

    visits = browsing_history.read("Default", since=BASE)

    assert [v.text for v in visits] == ["cricket scores", "Sussex weather"]
    assert browsing_history.sensitive("cancer symptoms", "google.com")
    assert browsing_history.sensitive("बैंक खाता", "example.org")
    assert browsing_history.sensitive("डॉक्टर", "example.org")
    assert not browsing_history.sensitive("Sussex weather", "example.org")
    assert not browsing_history.sensitive("walk along the embankment", "example.org")


@pytest.mark.parametrize("name", ["..\\x", "../x", "Default\\..\\x", "C:\\Windows", "C:/Users/x", "Profile x"])
def test_profile_name_outside_user_data_refused(name):
    with pytest.raises(HistoryError):
        browsing_history.read(name, since=0)


def test_copy_deleted_after_read_and_after_an_error():
    write_history("Default", [visit("https://news.example.org/a", "Story", BASE + 1)])
    assert browsing_history.read("Default", since=BASE)
    assert leftover_copies() == []

    broken = browsing_history.USER_DATA / "Profile 1"
    broken.mkdir(parents=True)
    (broken / "History").write_bytes(b"not a database" * 50)
    with pytest.raises(HistoryError):
        browsing_history.read("Profile 1", since=0)
    assert leftover_copies() == []

    stale = browsing_history.TMP / "stale-copy"
    stale.mkdir(parents=True)
    (stale / "History").write_bytes(b"old")
    browsing_history.clear_copies()
    assert not browsing_history.TMP.exists()


def test_missing_or_broken_file_raises_history_error(tmp_path):
    with pytest.raises(HistoryError) as missing:
        browsing_history.read("Profile 9", since=0)
    assert str(missing.value).isidentifier()

    other = browsing_history.USER_DATA / "Profile 2"
    other.mkdir(parents=True)
    con = sqlite3.connect(other / "History")
    con.execute("CREATE TABLE something_else(x INTEGER)")
    con.commit()
    con.close()
    with pytest.raises(HistoryError) as wrong_schema:
        browsing_history.read("Profile 2", since=0)
    assert str(wrong_schema.value).isidentifier()
    assert str(tmp_path) not in str(wrong_schema.value)


def test_bank_and_health_site_names_are_skipped_inside_a_word():
    write_history("Default", [
        visit("https://www.hdfcbank.com/", "Home", BASE + 1),
        visit("https://www.icicibank.com/", "Home", BASE + 2),
        visit("https://retail.onlinesbi.sbi/", "Home", BASE + 3),
        visit("https://www.apollohospitals.com/", "Home", BASE + 4),
        visit("https://www.netmeds.com/", "Home", BASE + 5),
        visit("https://pharmeasy.in/", "Home", BASE + 6),
        visit("https://example-embankment.org/", "Notes", BASE + 7),
        visit("https://sussex.ac.uk/", "Notes", BASE + 8),
    ])

    visits = browsing_history.read("Default", since=BASE)

    assert [v.site for v in visits] == ["example-embankment.org", "sussex.ac.uk"]


@pytest.mark.parametrize("text, expected", [
    # must be skipped: English, Hinglish and Devanagari words, short words with a closing word boundary
    ("hiv test near me", True), ("abortion", True), ("blood pressure", True), ("std treatment", True),
    ("kidney stones", True), ("mortgage rates", True), ("health insurance", True), ("emi calculator", True),
    ("debt help", True), ("credit score", True), ("mutual fund", True), ("stock price", True),
    ("viagra price", True), ("condom", True), ("escort service", True), ("karz kaise le", True),
    ("bimari ka ilaj", True), ("sugar ki dawai", True), ("लोन कैसे ले", True), ("सेक्स", True), ("कैंसर", True),
    # must be kept: the same letters inside ordinary words
    ("taxi booking", False), ("taxonomy of plants", False), ("sextant", False), ("Sussex weather", False),
    ("embankment walk", False), ("python decorators", False), ("stock pot recipe", False),
])
def test_sensitive_word_lists(text, expected):
    assert browsing_history.sensitive(text, "example.org") is expected


def test_all_profiles_reads_chrome_and_edge_with_local_state_names():
    write_history("Default", [], root=browsing_history.USER_DATA)
    write_history("Profile 1", [], root=browsing_history.USER_DATA)
    (browsing_history.USER_DATA / "Local State").write_text(json.dumps({
        "profile": {"info_cache": {"Default": {"name": "Vaibhav"}, "Profile 1": {"name": "   "}}}
    }), encoding="utf-8")

    write_history("Default", [], root=browsing_history.EDGE_USER_DATA)
    write_history("Profile 2", [], root=browsing_history.EDGE_USER_DATA)
    (browsing_history.EDGE_USER_DATA / "Local State").write_text(json.dumps({
        "profile": {"info_cache": {"Profile 2": {"name": "Work"}}}
    }), encoding="utf-8")

    assert browsing_history.profiles() == ["Default", "Profile 1"]
    assert browsing_history.all_profiles() == [
        {"id": "chrome:Default", "browser": "Chrome", "folder": "Default",
         "name": "Vaibhav", "label": "Chrome \u2014 Vaibhav (Default)"},
        {"id": "chrome:Profile 1", "browser": "Chrome", "folder": "Profile 1",
         "name": "Profile 1", "label": "Chrome \u2014 Profile 1"},
        {"id": "edge:Default", "browser": "Edge", "folder": "Default",
         "name": "Default", "label": "Edge \u2014 Default"},
        {"id": "edge:Profile 2", "browser": "Edge", "folder": "Profile 2",
         "name": "Work", "label": "Edge \u2014 Work (Profile 2)"},
    ]

    (browsing_history.EDGE_USER_DATA / "Local State").write_text("{bad json", encoding="utf-8")
    edge_only = [p for p in browsing_history.all_profiles() if p["browser"] == "Edge"]
    assert [p["label"] for p in edge_only] == ["Edge \u2014 Default", "Edge \u2014 Profile 2"]


def test_read_and_history_path_for_chrome_edge_and_legacy_profiles():
    write_history("Default", [visit("https://chrome.example.org/a", "Chrome page", BASE + 1)],
                  root=browsing_history.USER_DATA)
    write_history("Profile 1", [visit("https://edge.example.org/b", "Edge page", BASE + 2)],
                  root=browsing_history.EDGE_USER_DATA)

    assert browsing_history.history_path("Default") == browsing_history.USER_DATA / "Default" / "History"
    assert browsing_history.history_path("chrome:Default") == browsing_history.USER_DATA / "Default" / "History"
    assert browsing_history.history_path("edge:Profile 1") == browsing_history.EDGE_USER_DATA / "Profile 1" / "History"

    assert [v.text for v in browsing_history.read("Default", since=BASE)] == ["Chrome page"]
    assert [v.text for v in browsing_history.read("chrome:Default", since=BASE)] == ["Chrome page"]
    assert [v.text for v in browsing_history.read("edge:Profile 1", since=BASE)] == ["Edge page"]

    for bad in ("safari:Default", "edge:..\\x", "chrome:Profile x", "edge:"):
        with pytest.raises(HistoryError):
            browsing_history.read(bad, since=0)
