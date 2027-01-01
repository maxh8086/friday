"""
Sender tags on the first look (Step 2 of docs/superpowers/specs/2027-01-01-mail-sender-tags-design.md): the server's
first_look_tags message (drafts held, nothing saved), the labels in the ready message, the drafts on the screen, the
save that writes the drafts first, and the pick that honours them; plus static checks of the To do and Not to do
columns in both HUD pages. Made-up example.com data only; no network, no real data folder.
"""

import asyncio
import re
from pathlib import Path

import pytest

import kb_store
import mail_first_look as fl
import server
from test_listening import env, run, TIMEOUT   # noqa: F401
from test_first_look_server import (changeable, canned, trash_rows, usual_rows, held_look, ticked_keys, sent,   # noqa: F401
                                    last, STALE, ADDRESS)

HUD = Path(__file__).resolve().parents[1] / "hud"
DEALS = "deals@example.com"
NEWS = "news@example.com"


def look_id(env_):
    return env_.j.first_look["id"]


def tags_msg(env_, address, tags, look=None):
    return {"type": "first_look_tags", "look": look or look_id(env_), "address": address, "tags": tags}


def send_tags(env_, address, tags, look=None):
    run(env_, lambda: env_.j.first_look_hud(tags_msg(env_, address, tags, look)))


def rows_of(env_, address):
    return [row for group in env_.j.first_look["screen"]["groups"] for row in group["rows"]
            if row["address"] == address]


def row_key(env_, address):
    return rows_of(env_, address)[0]["key"]


# ---------------------------------------------------------------------------
# The ready message: the labels
# ---------------------------------------------------------------------------
def test_the_ready_message_lists_the_gmail_labels(env, monkeypatch):
    held_look(env, monkeypatch, tags={"Label_1": "Clients", "Label_2": "Receipts"})
    ready = last(env, "first_look")
    assert ready["labels"] == [{"id": "Label_1", "name": "Clients"}, {"id": "Label_2", "name": "Receipts"}]


# ---------------------------------------------------------------------------
# first_look_tags: drafts, cleaning, ticks, stale and unknown addresses
# ---------------------------------------------------------------------------
def test_tags_are_held_as_a_draft_and_nothing_is_saved(env, monkeypatch):
    held_look(env, monkeypatch)
    send_tags(env, DEALS, [["not", "trash", "on"]])
    reply = last(env, "first_look_tags")
    assert reply["address"] == DEALS
    assert reply["tags"] == [["not", "trash", "on"]]
    assert env.j.first_look["tag_drafts"][DEALS] == [("not", "trash", "on")]
    assert kb_store.sender_tags() == {}


def test_a_blocked_action_row_becomes_unticked(env, monkeypatch):
    held_look(env, monkeypatch)
    assert rows_of(env, DEALS)[0]["ticked"] is True
    send_tags(env, DEALS, [["not", "trash", "on"]])
    assert last(env, "first_look_tags")["ticked"] == {row_key(env, DEALS): False}
    assert rows_of(env, DEALS)[0]["ticked"] is False


def test_a_wanted_action_row_becomes_ticked(env, monkeypatch):
    held_look(env, monkeypatch)
    assert rows_of(env, NEWS)[0]["ticked"] is False          # a sender you usually trash starts unticked
    send_tags(env, NEWS, [["do", "trash", "on"]])
    assert last(env, "first_look_tags")["ticked"] == {row_key(env, NEWS): True}


def test_invalid_rows_are_cleaned_before_they_are_held(env, monkeypatch):
    held_look(env, monkeypatch)
    send_tags(env, DEALS, [["do", "nonsense", "on"], ["do", "label:Gone", "on"], ["do", "note:  Pay   the bill ", "on"],
                           ["maybe", "trash", "on"]])
    assert last(env, "first_look_tags")["tags"] == [["do", "note:Pay the bill", "on"]]


def test_a_stale_look_is_answered_and_holds_nothing(env, monkeypatch):
    held_look(env, monkeypatch)
    send_tags(env, DEALS, [["not", "trash", "on"]], look="0" * 32)
    assert any(STALE in str(m) for m in env.sent)
    assert sent(env, "first_look_tags") == []
    assert env.j.first_look.get("tag_drafts", {}) == {}


def test_an_address_not_on_the_screen_is_ignored(env, monkeypatch):
    held_look(env, monkeypatch)
    send_tags(env, "nobody@example.com", [["not", "trash", "on"]])
    assert sent(env, "first_look_tags") == []
    assert env.j.first_look.get("tag_drafts", {}) == {}


# ---------------------------------------------------------------------------
# The screen shows the drafts; save writes them first; the pick honours them
# ---------------------------------------------------------------------------
def test_the_ready_screen_shows_the_drafts(env, monkeypatch):
    held_look(env, monkeypatch)
    send_tags(env, DEALS, [["do", "note:Check the bill", "on"]])
    shown = [row for group in env.j.first_look_message()["screen"]["groups"] for row in group["rows"]
             if row["address"] == DEALS]
    assert shown and shown[0]["tags"] == [["do", "note:Check the bill", "on"]]


def test_save_writes_the_drafts_and_never_saves_a_blocked_row_as_confirmed(env, monkeypatch):
    held_look(env, monkeypatch)
    ticked = ticked_keys(env)
    send_tags(env, DEALS, [["do", "note:Check the bill", "on"], ["not", "trash", "on"]])
    run(env, lambda: asyncio.to_thread(env.j._first_look_save, env.j.first_look, env.j._ticked({"ticked": ticked})))
    saved = kb_store.sender_tags()[DEALS]
    assert ("not", "trash", "on") in saved and ("do", "note:Check the bill", "on") in saved
    assert kb_store.choices().get((DEALS, "trash")) != "confirmed"


def test_the_pick_uses_the_drafts(env, monkeypatch):
    held_look(env, monkeypatch)
    send_tags(env, DEALS, [["not", "trash", "on"]])
    seen = {}

    def fresh(rows, kind, replied, should_stop=None, tags=None):
        seen["tags"] = tags
        return []
    monkeypatch.setattr(fl, "fresh_mails", fresh)
    run(env, lambda: asyncio.to_thread(env.j._first_look_pick, lambda m: None, env.j.first_look, "trash",
                                       [row_key(env, DEALS)]))     # the row is unticked by the draft; pick it anyway
    assert ("not", "trash", "on") in seen["tags"][DEALS]


# ---------------------------------------------------------------------------
# Static checks of both HUD pages: the two columns, their chips, their wrap
# ---------------------------------------------------------------------------
PAGES = ["next.html", "index.html"]


@pytest.mark.parametrize("page", PAGES)
def test_the_table_has_to_do_and_not_to_do_after_what_you_did(page):
    text = (HUD / page).read_text(encoding="utf-8")
    assert re.search(r"<th>What you did</th><th>To do</th><th>Not to do</th>", text)


@pytest.mark.parametrize("page", PAGES)
def test_group_rows_span_all_seven_columns(page):
    text = (HUD / page).read_text(encoding="utf-8")
    assert "td.colSpan = 7;" in text and "td.colSpan = 6;" not in text and "td.colSpan = 4;" not in text


@pytest.mark.parametrize("page", PAGES)
def test_the_page_sends_first_look_tags_and_handles_its_reply(page):
    text = (HUD / page).read_text(encoding="utf-8")
    assert "type: 'first_look_tags'" in text
    assert "case 'first_look_tags':" in text


@pytest.mark.parametrize("page", PAGES)
def test_the_tag_cells_wrap_their_chips_and_the_table_still_scrolls(page):
    text = (HUD / page).read_text(encoding="utf-8")
    rule = re.search(r"#first-look-table td\.col-tags\s*\{([^}]*)\}", text)
    assert rule, "td.col-tags rule missing"
    assert re.search(r"white-space:\s*normal", rule.group(1))
    assert "min-width" in rule.group(1)
    assert "overflow-x" in text            # the table's container still scrolls sideways


@pytest.mark.parametrize("page", PAGES)
def test_the_override_confirm_names_the_sender_and_reason(page):
    text = (HUD / page).read_text(encoding="utf-8")
    assert "Let Friday trash" in text and "although it is" in text
    assert "textContent" in text


@pytest.mark.parametrize("page", PAGES)
def test_the_new_cells_have_no_innerhtml_from_mail_text(page):
    text = (HUD / page).read_text(encoding="utf-8")
    start = text.index("function firstLookTagCell")
    end = text.index("function firstLookLine(")
    assert "innerHTML" not in text[start:end]
