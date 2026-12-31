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


# ---------------------------------------------------------------------------
# Task 2: the memory socket (server.py)
# ---------------------------------------------------------------------------
import asyncio  # noqa: E402
import json  # noqa: E402
import logging  # noqa: E402
import sys  # noqa: E402
from datetime import datetime  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent.parent))
import private_items  # noqa: E402
import server  # noqa: E402
import winhello  # noqa: E402

SERVER_SOURCE = (Path(__file__).parent.parent / "server.py").read_text(encoding="utf-8")


class FakeWs:
    def __init__(self):
        self.sent = []

    async def send_json(self, message):
        self.sent.append(message)


class Clock:
    def __init__(self):
        self.now = T0


@pytest.fixture
def gate(monkeypatch):
    """A fresh gate, closed, whose check always verifies. No Windows Hello prompt."""
    clock = Clock()
    g = winhello.Gate(clock=lambda: clock.now, verifier=lambda message: "verified", locked_screen=lambda: False)
    monkeypatch.setattr(private_items, "GATE", g)
    g.clock = clock
    return g


def bare_friday():
    return server.Friday.__new__(server.Friday)


def run(coro):
    return asyncio.run(coro)


def seed_mixed():
    add("Mira", "likes", "tea", "Mira likes tea.", T0)
    add("Asha", "has", "Blue Notebook", "Asha has a Blue Notebook.", T0 + 10, private=True)
    add("Ravi", "helps_with", "Atlas", "Ravi helps with Atlas.", T0 + 20)


def test_locked_message_has_no_private_text_subject_or_date(gate):
    add("Mira", "likes", "tea", "Mira likes tea.", T0)
    add("Ravi", "helps_with", "Atlas", "Ravi helps with Atlas.", T0 + 20)
    private_day = datetime.fromtimestamp(T0 + 400 * 86400).strftime("%Y-%m-%d")   # a day no public row has
    add("Asha", "has", "Blue Notebook", "Asha has a Blue Notebook.", T0 + 400 * 86400, private=True)
    msg = run(bare_friday().memory_message())
    text = json.dumps(msg)
    assert msg["type"] == "memory" and msg["state"] == "ok"
    assert msg["locked"] == 1
    assert "Asha" not in text and "Blue Notebook" not in text and private_day not in text
    assert [item["text"] for item in msg["items"]] == ["Ravi helps with Atlas.", "Mira likes tea."]


def test_open_message_includes_private_items_and_locked_is_zero(gate):
    seed_mixed()
    gate.unlock("check")
    msg = run(bare_friday().memory_message())
    texts = [item["text"] for item in msg["items"]]
    assert "Asha has a Blue Notebook." in texts
    assert msg["locked"] == 0


def test_items_have_text_source_and_date(gate):
    add("Mira", "likes", "tea", "Mira likes tea.", T0)
    msg = run(bare_friday().memory_message())
    assert msg["items"] == [{"text": "Mira likes tea.", "source": "You said",
                             "date": datetime.fromtimestamp(T0).strftime("%Y-%m-%d")}]


def test_other_sources_are_named_with_a_capital(gate):
    add("Mira", "reads", "Notes", "Mira reads the notes.", T0, source_kind="note")
    gate.unlock("check")
    msg = run(bare_friday().memory_message())
    assert msg["items"][0]["source"] == "Note"


def test_web_source_shows_host_names_only_not_the_long_addresses(gate):
    kb_store.remember(parsed("Atlas", "launched_in", "2026"), "Atlas launched in 2026.", source_kind="web",
                      source_ref="https://www.alpha-news.example/a/very/long/path?id=123&token=abcdef\n"
                                 "https://beta-review.example/2026/reports/annual?ref=feed\n"
                                 "https://gamma-docs.example/guide/page-7#section-long-anchor-text\n"
                                 "https://delta-blog.example/posts/atlas-launch-notes-final?utm=x",
                      now=T0)
    gate.unlock("check")
    source = run(bare_friday().memory_message())["items"][0]["source"]
    assert source == "Web: alpha-news.example, beta-review.example, gamma-docs.example"
    assert "/" not in source and "?" not in source and "token" not in source


def test_web_source_without_addresses_is_just_web(gate):
    kb_store.remember(parsed("Atlas", "launched_in", "2026"), "Atlas launched in 2026.", source_kind="web", now=T0)
    gate.unlock("check")
    assert run(bare_friday().memory_message())["items"][0]["source"] == "Web"


def test_gate_closing_during_the_read_leaves_no_private_row(gate, monkeypatch):
    seed_mixed()
    gate.unlock("check")                                   # open when the read starts
    real = kb_store.panel_facts

    def read_then_lock(include_private):
        result = real(include_private)
        gate.lock()                                        # the gate closes while the list is being read
        return result
    monkeypatch.setattr(kb_store, "panel_facts", read_then_lock)
    msg = run(bare_friday().memory_message())
    text = json.dumps(msg)
    assert "Asha" not in text and "Blue Notebook" not in text
    assert msg["locked"] == 1


def test_unreadable_database_gives_error_message_not_a_crash(gate, tmp_path, monkeypatch):
    bad = tmp_path / "broken.db"
    bad.write_bytes(b"not a database" * 50)
    monkeypatch.setattr(kb_store, "PATH", bad)
    msg = run(bare_friday().memory_message())
    assert msg == {"type": "memory", "state": "error", "items": [], "locked": 0}


def test_only_the_asking_client_receives_the_list(gate):
    seed_mixed()
    asking, other = FakeWs(), FakeWs()
    friday = bare_friday()
    friday.clients = {asking, other}
    run(friday._send_memory(asking))
    assert len(asking.sent) == 1 and asking.sent[0]["type"] == "memory"
    assert other.sent == []


def test_memory_list_message_is_answered_as_its_own_task_for_the_asker():
    start = SERVER_SOURCE.index('elif kind == "memory_list"')
    handler = "\n".join(SERVER_SOURCE[start:].split("\n")[:2])     # the elif line and its body
    assert "asyncio.create_task(friday._send_memory(ws))" in handler


def test_private_state_is_sent_before_the_busy_check(gate):
    async def body():
        sent = []
        friday = bare_friday()
        friday.busy = True
        friday._private_pending = False
        friday.loop = asyncio.get_running_loop()
        friday.send_from_thread = lambda message: sent.append(message)
        friday._private_changed(True)
        assert {"type": "private_state", "open": True} in sent     # sent while the turn is still running
        assert friday._private_pending is True                     # the transcript resend still waits
    run(body())


def test_private_state_closed_is_sent_when_idle(gate):
    sent = []
    friday = bare_friday()
    friday.busy = False
    friday.loop = object()
    friday.send_from_thread = lambda message: sent.append(message)
    friday._private_changed(False)
    assert {"type": "private_state", "open": False} in sent


def test_opening_the_list_never_unlocks(gate, monkeypatch):
    seed_mixed()

    def no_prompt(message):
        raise AssertionError("the list must not start a Windows Hello check")
    monkeypatch.setattr(gate, "unlock", no_prompt)
    run(bare_friday().memory_message())


def test_nothing_from_a_fact_is_logged(gate, caplog):
    add("Asha", "has", "Blue Notebook", "Asha has a Blue Notebook.", T0, private=True)
    add("Mira", "likes", "tea", "Mira likes tea.", T0 + 1)
    with caplog.at_level(logging.DEBUG):
        run(bare_friday().memory_message())
    assert "Asha" not in caplog.text and "Blue Notebook" not in caplog.text and "Mira" not in caplog.text


# ---------------------------------------------------------------------------
# Task 3: the two screens (read as text, like the other HUD tests)
# ---------------------------------------------------------------------------
import re  # noqa: E402

HUD = Path(__file__).parent.parent / "hud"
INDEX = (HUD / "index.html").read_text(encoding="utf-8")
NEXT = (HUD / "next.html").read_text(encoding="utf-8")
MEMORY_IDS = ["memory-open", "view-memory", "memory-search", "memory-rows", "memory-note",
              "memory-locked", "memory-unlock", "memory-back", "memory-locked-text"]
LINES = ["Nothing remembered yet.", "No match.", "Memory can't be opened."]


def block(text, start, end):
    """The text from the first start marker up to the next end marker."""
    a = text.index(start)
    return text[a:text.index(end, a)]


def js_block(text):
    """The Memory functions of a page: from requestMemory to the end marker placed after them."""
    return block(text, "function requestMemory", "// ---------- end memory panel")


def test_both_pages_have_every_memory_id():
    for name, text in (("index.html", INDEX), ("next.html", NEXT)):
        for ident in MEMORY_IDS:
            assert f'id="{ident}"' in text, f"{ident} missing from {name}"


def test_index_has_the_memory_button_with_a_brain_icon_last_in_the_left_column():
    left = block(INDEX, 'class="col left"', "<!-- CORE -->")
    assert 'id="memory-open"' in left
    button = left[left.index('id="memory-open"') - 200:left.index('id="memory-open"') + 600]
    assert "<svg" in button and "Memory" in button
    assert left.index('id="memory-open"') > left.index("Study")        # the last panel of the column


def test_index_memory_view_has_a_way_back_to_command():
    view = block(INDEX, 'id="view-memory"', "</section>")
    assert 'id="memory-back"' in view
    assert "$('memory-back').onclick = () => showTab('command')" in INDEX


def test_next_has_the_memory_nav_button_and_a_dialog_like_usage():
    assert 'data-open="memory"' in NEXT
    nav = block(NEXT, 'class="nav"', "</nav>")
    assert "Sessions" in nav and "Usage" in nav and 'data-open="memory"' in nav
    assert re.search(r'<dialog class="pnl" id="panel-memory"', NEXT)
    dialog = block(NEXT, 'id="panel-memory"', "</dialog>")
    assert 'id="view-memory"' in dialog and "data-close" in dialog


def test_next_showtab_and_close_handle_memory():
    show = block(NEXT, "function showTab(name)", "\n}\n")
    assert "'memory'" in show and "requestMemory()" in show and "clearMemoryRows()" in show
    assert "['sessions', 'usage', 'memory'].forEach(n => $('panel-' + n).addEventListener" in NEXT   # leaving returns to Command


def test_index_showtab_handles_memory_and_leaving_clears_rows():
    show = block(INDEX, "function showTab(name)", "\n}\n")
    assert "view-memory" in show and "clearMemoryRows()" in show and "requestMemory()" in show


def test_both_pages_handle_memory_and_private_state_messages():
    for name, text in (("index.html", INDEX), ("next.html", NEXT)):
        assert "case 'memory':" in text, name
        assert "case 'private_state':" in text, name
        assert "type: 'memory_list'" in text, name
        assert "type: 'private_unlock'" in text, name


def test_render_has_no_innerhtml_in_either_page():
    for name, text in (("index.html", INDEX), ("next.html", NEXT)):
        body = js_block(text)
        assert "innerHTML" not in body and "insertAdjacentHTML" not in body, name
        assert "textContent" in body, name


def test_rows_are_cleared_before_the_new_request_in_both_pages():
    for name, text in (("index.html", INDEX), ("next.html", NEXT)):
        body = block(text, "function requestMemory", "\n}\n")
        assert body.index("clearMemoryRows()") < body.index("type: 'memory_list'"), name


def test_disconnect_clears_the_held_rows_in_both_pages():
    for name, text in (("index.html", INDEX), ("next.html", NEXT)):
        assert "clearMemoryRows()" in block(text, "function goOffline", "\n}\n"), name


def test_private_state_closed_clears_before_asking_again():
    for name, text in (("index.html", INDEX), ("next.html", NEXT)):
        body = block(text, "function privateStateChanged", "\n}\n")
        assert "clearMemoryRows()" in body and "requestMemory()" in body, name
        assert body.index("clearMemoryRows()") < body.index("requestMemory()"), name


def test_states_lines_are_shown_in_both_pages():
    for name, text in (("index.html", INDEX), ("next.html", NEXT)):
        for line in LINES:
            assert line in text, f"{line!r} missing from {name}"
        assert "private item" in text and "(locked)" in text, name


def test_search_box_has_a_label_and_filters_text_and_source():
    for name, text in (("index.html", INDEX), ("next.html", NEXT)):
        assert re.search(r'<label[^>]*for="memory-search"', text), name
        body = js_block(text)
        assert "toLowerCase()" in body and "includes(" in body, name
        assert "source" in body and "text" in body, name


def test_memory_view_reply_from_a_closed_view_is_not_kept():
    for name, text in (("index.html", INDEX), ("next.html", NEXT)):
        body = block(text, "function memoryReceived", "\n}\n")
        assert "activeTab !== 'memory'" in body, name


# ---------------------------------------------------------------------------
# Review corrections (text checks on both pages)
# ---------------------------------------------------------------------------
def test_nothing_remembered_line_only_after_a_loaded_reply():
    for name, text in (("index.html", INDEX), ("next.html", NEXT)):
        assert "let memoryLoaded = false" in text, name
        render = js_block(text)
        assert "memoryLoaded" in block(text, "function renderMemory", "\n}\n"), name
        assert "memoryLoaded" in block(text, "function memoryReceived", "\n}\n"), name
        clear = block(text, "function clearMemoryRows", "\n}\n")
        assert "memoryLoaded = false" in clear and "memoryError = false" in clear, name
        assert "Nothing remembered yet." in render, name


def test_index_showtab_keeps_the_tablist_reachable_on_the_memory_view():
    show = block(INDEX, "function showTab(name)", "\n}\n")
    assert "tabIndex = 0" in show and "inTabs" in show, "Command must take tabIndex 0 when no tab is selected"


def test_next_hides_the_back_button_and_fits_the_table():
    assert re.search(r"#memory-back\s*\{[^}]*display:\s*none", NEXT)
    assert re.search(r"#panel-memory\s+caption\s*\{[^}]*text-align:\s*left", NEXT)
    assert re.search(r"#panel-memory\s+table\s*\{[^}]*table-layout:\s*fixed", NEXT)
    assert re.search(r"#panel-memory[^{]*td\s*\{[^}]*overflow-wrap:\s*anywhere", NEXT)


def test_date_cell_does_not_wrap_on_both_pages():
    for name, text in (("index.html", INDEX), ("next.html", NEXT)):
        assert re.search(r"\.memory-date\s*\{[^}]*white-space:\s*nowrap", text), name
        assert "memory-date" in js_block(text), name


def test_opening_the_view_focuses_search_and_unlock_moves_focus_away():
    for name, text in (("index.html", INDEX), ("next.html", NEXT)):
        assert "$('memory-search').focus()" in text, name
        render = block(text, "function renderMemory", "\n}\n")
        assert "document.activeElement === $('memory-unlock')" in render, name
        assert "$('memory-search').focus()" in render, name
