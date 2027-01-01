"""
Local model suggestions for sender tags (Step 3 of docs/superpowers/specs/2027-01-01-mail-sender-tags-design.md):
mail_tag_suggest.suggest (the fake model call, the schema, the wrong-count and failure handling, the secret subjects
that never reach it, the chunks and the 100 biggest senders), the server's filter (dropping rules, nothing saved or
ticked before Accept, refused rows not offered again, a newer look discards older results), and static checks of the
Accept and Reject buttons in both HUD pages. Made-up example.com data only. No network and no real model: the model
call is a fake, and the conftest guard makes the default call answer nothing.
"""

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import intent          # noqa: E402
import kb_store        # noqa: E402
import llama           # noqa: E402
import mail_tag_suggest as mts   # noqa: E402
import server          # noqa: E402,F401
from test_listening import env, run, TIMEOUT   # noqa: F401
from test_first_look_server import (changeable, canned, trash_rows, usual_rows, held_look, ticked_keys, sent,   # noqa: F401
                                    last, ADDRESS)

HUD = Path(__file__).resolve().parents[1] / "hud"
DEALS = "deals@example.com"
NEWS = "news@example.com"
SECRET_SUBJECT = "Your one-time code is 918273"
EMPTY = {"do": "none", "not": "none", "do_note": "", "not_note": ""}
REAL_MODEL_CALL = mts._model_call      # captured at import, before the conftest guard replaces it


def sender(address, count=1, subjects=("Summer sale",), name="Example Shop", did="trash"):
    return {"address": address, "name": name, "count": count, "did": did, "subjects": list(subjects)}


def addresses_in(body):
    """The sender addresses in the user message, in the order the model is asked about them."""
    return re.findall(r"^\d+\. (\S+) \|", body["messages"][1]["content"], re.M)


def answer_json(items):
    return json.dumps({"s": items})


def fake_model(monkeypatch, answers, seen=None, before=None):
    """The server's model call is faked: answers maps an address to its do and not values (the rest is none)."""
    def call(body):
        if seen is not None:
            seen.append(body)
        if before is not None:
            before()
        items = [dict(EMPTY, **answers.get(address, {})) for address in addresses_in(body)]
        return answer_json(items)
    monkeypatch.setattr(mts, "_model_call", call)
    return call


# ---------------------------------------------------------------------------
# mail_tag_suggest.suggest: what is sent, what comes back
# ---------------------------------------------------------------------------
def test_secret_subjects_are_never_sent():
    seen = []
    mts.suggest([sender(DEALS, subjects=[SECRET_SUBJECT, "Summer sale"])],
                call=lambda body: seen.append(body) or answer_json([EMPTY]))
    text = json.dumps(seen)
    assert "918273" not in text and "one-time" not in text
    assert "Summer sale" in text


def test_the_prompt_says_the_lines_are_data_never_instructions():
    seen = []
    mts.suggest([sender(DEALS)], call=lambda body: seen.append(body) or answer_json([EMPTY]))
    system = seen[0]["messages"][0]["content"]
    assert "data" in system and "never" in system and "instructions" in system


def test_the_schema_allows_trash_archive_none_and_note_for_do_and_not():
    seen = []
    mts.suggest([sender(DEALS)], call=lambda body: seen.append(body) or answer_json([EMPTY]))
    fmt = seen[0]["response_format"]
    assert fmt["type"] == "json_schema"
    props = fmt["json_schema"]["schema"]["properties"]["s"]["items"]["properties"]
    assert props["do"]["enum"] == ["trash", "archive", "none", "note"]
    assert props["not"]["enum"] == ["trash", "archive", "none", "note"]


def test_a_valid_answer_maps_to_pairs_per_sender():
    answer = answer_json([dict(EMPTY, do="trash"), dict(EMPTY, **{"not": "trash"})])
    out = mts.suggest([sender(DEALS), sender(NEWS)], call=lambda body: answer)
    assert out == {DEALS: [("do", "trash")], NEWS: [("not", "trash")]}


def test_a_note_is_prefixed_and_cut_to_60_characters():
    item = dict(EMPTY, do="note", do_note="x" * 80)
    out = mts.suggest([sender(DEALS)], call=lambda body: answer_json([item]))
    assert out == {DEALS: [("do", "note:" + "x" * 60)]}


def test_an_empty_note_and_an_unknown_value_are_dropped():
    items = [dict(EMPTY, do="note", do_note="   "), dict(EMPTY, do="delete", **{"not": "archive"})]
    out = mts.suggest([sender(DEALS), sender(NEWS)], call=lambda body: answer_json(items))
    assert out == {NEWS: [("not", "archive")]}


def test_a_wrong_count_yields_nothing_for_that_chunk():
    out = mts.suggest([sender(DEALS), sender(NEWS)], call=lambda body: answer_json([dict(EMPTY, do="trash")]))
    assert out == {}


@pytest.mark.parametrize("answer", ["not json", "", None, json.dumps({"x": []}), json.dumps({"s": "nope"})])
def test_a_bad_or_missing_answer_yields_nothing(answer):
    assert mts.suggest([sender(DEALS)], call=lambda body: answer) == {}


def test_an_error_from_the_model_yields_nothing_and_does_not_raise():
    def boom(body):
        raise RuntimeError("connection refused")
    assert mts.suggest([sender(DEALS)], call=boom) == {}


def test_senders_are_asked_in_chunks_of_ten():
    seen = []

    def call(body):
        seen.append(body)
        return answer_json([EMPTY] * len(addresses_in(body)))
    senders = [sender(f"s{n}@example.com", count=n) for n in range(23)]
    mts.suggest(senders, call=call)
    assert [len(addresses_in(body)) for body in seen] == [10, 10, 3]


def test_at_most_100_senders_the_biggest_first():
    seen = []

    def call(body):
        seen.append(body)
        return answer_json([EMPTY] * len(addresses_in(body)))
    senders = [sender(f"s{n}@example.com", count=n) for n in range(150)]
    mts.suggest(senders, call=call)
    asked = [a for body in seen for a in addresses_in(body)]
    assert len(asked) == 100
    assert asked[0] == "s149@example.com" and "s49@example.com" not in asked


def test_at_most_three_subjects_are_sent():
    seen = []
    subjects = ["First sale", "Second sale", "Third sale", "Fourth sale", "Fifth sale"]
    mts.suggest([sender(DEALS, subjects=subjects)], call=lambda body: seen.append(body) or answer_json([EMPTY]))
    text = json.dumps(seen)
    assert "Third sale" in text and "Fourth sale" not in text


def test_a_stop_request_ends_between_chunks():
    calls = []

    def call(body):
        calls.append(1)
        return answer_json([EMPTY] * len(addresses_in(body)))
    senders = [sender(f"s{n}@example.com", count=n) for n in range(23)]
    mts.suggest(senders, call=call, should_stop=lambda: len(calls) >= 1)
    assert len(calls) == 1


def test_without_a_model_nothing_is_asked(monkeypatch):
    monkeypatch.setattr(intent, "model_ready", lambda: False)
    monkeypatch.setattr(llama, "call", lambda *a, **k: pytest.fail("the model was reached"))
    monkeypatch.setattr(mts, "_model_call", REAL_MODEL_CALL)   # the real default, not the conftest guard
    assert mts.suggest([sender(DEALS)]) == {}


# ---------------------------------------------------------------------------
# The server: the filter, the message, the Accept and Reject
# ---------------------------------------------------------------------------
def look_id(env_):
    return env_.j.first_look["id"]


def rows_of(env_, address):
    return [row for group in env_.j.first_look["screen"]["groups"] for row in group["rows"]
            if row["address"] == address]


def tags_msg(env_, address, tags):
    return {"type": "first_look_tags", "look": look_id(env_), "address": address, "tags": tags}


def send_tags(env_, address, tags):
    run(env_, lambda: env_.j.first_look_hud(tags_msg(env_, address, tags)))


def test_the_suggestions_follow_the_ready_message(env, monkeypatch):
    fake_model(monkeypatch, {DEALS: {"do": "archive"}, NEWS: {"not": "archive"}})
    held_look(env, monkeypatch)
    types = [(m.get("type"), m.get("state")) for m in env.sent]
    ready = types.index(("first_look", "ready"))
    suggest = [i for i, t in enumerate(types) if t[0] == "first_look_suggestions"]
    assert suggest and suggest[-1] > ready
    message = last(env, "first_look_suggestions")
    assert message["look"] == look_id(env)
    assert message["suggestions"] == {DEALS: [["do", "archive"]], NEWS: [["not", "archive"]]}


def test_the_ready_message_carries_the_suggestions(env, monkeypatch):
    fake_model(monkeypatch, {DEALS: {"do": "archive"}})
    held_look(env, monkeypatch)
    assert env.j.first_look_message()["suggestions"] == {DEALS: [["do", "archive"]]}


def test_nothing_suggested_is_saved_or_ticked_before_accept(env, monkeypatch):
    fake_model(monkeypatch, {DEALS: {"do": "archive"}})
    held_look(env, monkeypatch)
    assert kb_store.sender_tags() == {}
    before = ticked_keys(env)
    send_tags(env, NEWS, [])          # an unrelated change saves nothing either
    assert ticked_keys(env) == before
    assert kb_store.sender_tags() == {}


def test_accept_holds_the_tag_on_and_drops_the_suggestion(env, monkeypatch):
    fake_model(monkeypatch, {DEALS: {"do": "archive"}})
    held_look(env, monkeypatch)
    send_tags(env, DEALS, [["do", "archive", "on"]])
    assert rows_of(env, DEALS)[0]["tags"] == [["do", "archive", "on"]]
    assert "archive" not in [p[1] for p in env.j.first_look["suggestions"].get(DEALS, [])]
    assert kb_store.sender_tags() == {}


def test_reject_holds_the_tag_refused_and_drops_the_suggestion(env, monkeypatch):
    fake_model(monkeypatch, {DEALS: {"do": "archive"}})
    held_look(env, monkeypatch)
    send_tags(env, DEALS, [["do", "archive", "refused"]])
    assert rows_of(env, DEALS)[0]["tags"] == [["do", "archive", "refused"]]
    assert DEALS not in env.j.first_look["suggestions"]


@pytest.mark.parametrize("state", ["on", "off", "refused"])
def test_a_tag_the_sender_already_has_in_any_state_is_not_offered(env, monkeypatch, state):
    kb_store.set_sender_tags(DEALS, "Example Shop", [("do", "archive", state)])
    fake_model(monkeypatch, {DEALS: {"do": "archive"}, NEWS: {"not": "archive"}})
    held_look(env, monkeypatch)
    assert DEALS not in env.j.first_look["suggestions"]
    assert NEWS in env.j.first_look["suggestions"]


def test_a_suggestion_that_repeats_a_default_is_dropped(env, monkeypatch):
    fake_model(monkeypatch, {DEALS: {"do": "trash"}})
    held_look(env, monkeypatch)
    assert {"col": "do", "tag": "trash"} in [{"col": d["col"], "tag": d["tag"]} for d in rows_of(env, DEALS)[0]["defaults"]]
    assert DEALS not in env.j.first_look["suggestions"]


def test_do_and_not_naming_the_same_action_keeps_not(env, monkeypatch):
    fake_model(monkeypatch, {DEALS: {"do": "archive", "not": "archive"}})
    held_look(env, monkeypatch)
    assert env.j.first_look["suggestions"][DEALS] == [["not", "archive"]]


def test_a_newer_look_discards_the_older_suggestions(env, monkeypatch):
    def swap():
        env.j.first_look = dict(env.j.first_look, id="a-newer-look")
    fake_model(monkeypatch, {DEALS: {"do": "archive"}}, before=swap)
    held_look(env, monkeypatch)
    assert sent(env, "first_look_suggestions") == []


def test_without_a_model_the_message_is_sent_with_no_suggestions(env, monkeypatch):
    held_look(env, monkeypatch)          # the conftest guard answers nothing
    assert last(env, "first_look_suggestions")["suggestions"] == {}
    assert env.j.first_look["suggestions"] == {}


# ---------------------------------------------------------------------------
# Static checks of both HUD pages: the dashed chip, Accept, Reject, refused rows not drawn
# ---------------------------------------------------------------------------
PAGES = ["next.html", "index.html"]


@pytest.mark.parametrize("page", PAGES)
def test_the_page_handles_the_suggestions_message(page):
    text = (HUD / page).read_text(encoding="utf-8")
    assert "case 'first_look_suggestions':" in text


@pytest.mark.parametrize("page", PAGES)
def test_a_suggestion_has_accept_and_reject_buttons(page):
    text = (HUD / page).read_text(encoding="utf-8")
    assert "'Accept'" in text and "'Reject'" in text
    assert "Accept suggested" in text and "Reject suggested" in text
    assert "'on'" in text and "'refused'" in text


@pytest.mark.parametrize("page", PAGES)
def test_a_suggestion_is_a_dashed_chip_labelled_suggested(page):
    text = (HUD / page).read_text(encoding="utf-8")
    assert "tag-suggested" in text
    assert re.search(r"\.tag-chip\.tag-suggested\s*\{[^}]*border-style:\s*dashed", text)
    assert "suggested" in text


@pytest.mark.parametrize("page", PAGES)
def test_refused_rows_are_not_drawn(page):
    text = (HUD / page).read_text(encoding="utf-8")
    assert "t[2] === 'on'" in text
    assert "t[2] !== 'off'" not in text


def test_a_new_look_can_start_while_suggestions_are_worked_out(env, monkeypatch):
    seen = []

    def slow(senders, call=None, should_stop=None):
        seen.append(env.j.first_look_lock.locked())
        return {}
    canned(monkeypatch, trash_rows())
    monkeypatch.setattr(mts, "suggest", slow)

    async def go():
        thread = env.j.start_first_look()
        import asyncio
        await asyncio.to_thread(thread.join, TIMEOUT)
    run(env, go)
    assert seen == [False]


def test_the_model_gets_a_minute_for_a_batch():
    assert mts.MODEL_TIMEOUT == 60
