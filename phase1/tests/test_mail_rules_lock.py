"""The mail rules panel needs the owner (spec B): the unlocked gate, a spoken request whose own voice is the owner, or a
Windows Hello check. A voice pass lasts 300 seconds, does not open the gate, and ends on a Windows lock or when private
items lock. A shared computer never prompts. The tests never call Windows Hello or the speaker model: the gate is a
fake, and the voice checks are stubs. Made-up mail only; Google is a fake."""

import asyncio
import time
from pathlib import Path

import numpy as np
import pytest

import google_auth
import kb_store
import mail_rules
import private_items
import server
import settings
import speakers
import winhello
from test_listening import env, run, TIMEOUT   # noqa: F401
from test_google_server import friday_lines, no_model   # noqa: F401
from test_mail_rules_store import _load, _batch, _sender_id, _habit, NOW, ACME


class FakeGate:
    """Stands in for private_items.GATE: answers each Windows Hello check with `answer` and records the prompts."""

    def __init__(self, unlocked=False, answer="verified"):
        self.open = unlocked
        self.answer = answer
        self.calls = []
        self.on_change = None

    def unlocked(self):
        return self.open

    def unlock(self, message):
        self.calls.append(message)
        if self.open:
            return "verified"
        if self.answer == "verified":
            self.open = True
        return self.answer

    def lock(self):
        self.open = False


@pytest.fixture
def gate(monkeypatch):
    fake = FakeGate()
    monkeypatch.setattr(private_items, "GATE", fake)
    return fake


@pytest.fixture
def personal(env, monkeypatch):
    """A personal computer with Google connected, no mail read, the screen unlocked."""
    monkeypatch.setattr(server.settings, "is_personal", lambda: True)
    monkeypatch.setattr(google_auth, "status", lambda: "connected")
    monkeypatch.setattr(mail_rules.mail, "replied_threads", lambda: set())
    monkeypatch.setattr(mail_rules, "candidates", lambda rule, replied: [])
    monkeypatch.setattr(winhello, "locked_screen", lambda probe=None: False)
    return env


def _ask_habit():
    _load(*_batch(address=ACME, category="promotions", count=10, span_days=7, handled=10))
    return _sender_id(ACME)


def _panels(env):
    return [m for m in env.sent if m.get("type") == "mail_rules"]


def _owner_clip(monkeypatch, verdict="owner", load=None):
    """A spoken clip with stubs for the speaker model: the print is enrolled and the score gives this verdict."""
    monkeypatch.setattr(speakers, "load", load or (lambda model: np.ones(3)))
    monkeypatch.setattr(speakers, "clip_score", lambda embed, audio, rate, print_: 0.9)
    monkeypatch.setattr(speakers, "verdict", lambda value: verdict)
    logged = []
    monkeypatch.setattr(speakers, "log", lambda kind, value: logged.append((kind, value)))
    return logged


def _speaker_model(env, monkeypatch):
    monkeypatch.setattr(env.j, "_speaker_embedder", lambda: (lambda part, rate: np.ones(3)))


def _clip():
    return np.zeros(16000, np.float32)


def _say(env, text, clip=None, source="voice"):
    async def go():
        await asyncio.wait_for(env.j.handle(text, source=source, clip=clip), TIMEOUT)
        await asyncio.sleep(0.05)
    run(env, go)


# ---------------------------------------------------------------------------
# The panel's owner check
# ---------------------------------------------------------------------------
def test_an_unlocked_gate_opens_the_panel_without_windows_hello(personal, gate):
    gate.open = True
    run(personal, lambda: personal.j.mail_rules_send())
    assert len(_panels(personal)) == 1 and gate.calls == []


def test_the_owners_voice_opens_the_panel_without_windows_hello(personal, gate, monkeypatch):
    _speaker_model(personal, monkeypatch)
    logged = _owner_clip(monkeypatch, "owner")
    _say(personal, "show my mail rules", clip=_clip())
    assert server.MAIL_RULES_LINE[0] in friday_lines(personal)
    assert len(_panels(personal)) == 1
    assert gate.calls == [] and gate.open is False      # the pass does not open private items
    assert logged == []                                  # the verdict is not written to the score log


def test_an_unsure_voice_asks_windows_hello(personal, gate, monkeypatch):
    _speaker_model(personal, monkeypatch)
    _owner_clip(monkeypatch, "unsure")
    _say(personal, "show my mail rules", clip=_clip())
    assert len(gate.calls) == 1
    assert len(_panels(personal)) == 1 and server.MAIL_RULES_LINE[0] in friday_lines(personal)


def test_a_failed_hello_after_an_unsure_voice_sends_no_panel_data(personal, gate, monkeypatch):
    _speaker_model(personal, monkeypatch)
    _owner_clip(monkeypatch, "other")
    gate.answer = "cancelled"
    _say(personal, "show my mail rules", clip=_clip())
    assert _panels(personal) == []
    assert private_items.reply("unlock", "cancelled") in friday_lines(personal)
    assert server.MAIL_RULES_LINE[0] not in friday_lines(personal)


def test_a_typed_request_without_a_voice_asks_windows_hello(personal, gate):
    _say(personal, "show my mail rules", source="typed")
    assert len(gate.calls) == 1 and len(_panels(personal)) == 1


def test_a_typed_request_with_a_failed_hello_says_unavailable_and_sends_nothing(personal, gate):
    gate.answer = "unavailable"
    _say(personal, "show my mail rules", source="typed")
    assert private_items.reply("unlock", "unavailable") in friday_lines(personal)
    assert _panels(personal) == []


def test_the_panel_button_asks_windows_hello_and_sends_a_locked_panel_when_it_fails(personal, gate):
    gate.answer = "cancelled"
    run(personal, lambda: personal.j.mail_rules_send("mail_rules_open", {}))
    message = _panels(personal)[-1]
    assert message["message"] == private_items.reply("unlock", "cancelled")
    assert message["rules"] == [] and message["asks"] == []
    assert len(gate.calls) == 1


def test_a_failed_hello_applies_no_answer(personal, gate):
    sid = _ask_habit()
    gate.answer = "cancelled"
    message = _panels_after(personal, "mail_rules_answer", {"key": f"{sid}:trash:promotions", "yes": True}, gate)
    assert _habit(sid, "promotions", "trash") == "counting"
    assert message["rules"] == [] and message["asks"] == []


def test_a_failed_hello_applies_no_stop(personal, gate):
    sid = _ask_habit()
    kb_store.set_habit(sid, "promotions", "trash", "confirmed")
    gate.answer = "cancelled"
    _panels_after(personal, "mail_rules_stop", {"key": f"{sid}:trash:promotions"}, gate)
    assert _habit(sid, "promotions", "trash") == "confirmed"


def _panels_after(env, kind, msg, gate):
    run(env, lambda: env.j.mail_rules_send(kind, dict(msg)))
    return _panels(env)[-1]


def test_a_shared_computer_answers_first_and_never_asks_windows_hello(env, gate, monkeypatch):
    monkeypatch.setattr(server.settings, "is_personal", lambda: False)
    run(env, lambda: env.j.mail_rules_send("mail_rules_open", {}))
    assert _panels(env)[-1]["message"] == settings.off_text("Google")
    assert gate.calls == []


def test_a_shared_computer_voice_request_never_asks_windows_hello(env, gate, monkeypatch):
    monkeypatch.setattr(server.settings, "is_personal", lambda: False)
    _say(env, "show my mail rules", clip=_clip())
    assert settings.off_text("Google") in friday_lines(env) and gate.calls == []


def test_the_owner_check_is_not_held_under_the_mail_job_lock(personal, gate):
    seen = []
    original = gate.unlock

    def spy(message):
        seen.append(personal.j.mail_job_lock.locked())
        return original(message)
    gate.unlock = spy
    run(personal, lambda: personal.j.mail_rules_send("mail_rules_open", {}))
    assert seen == [False]


# ---------------------------------------------------------------------------
# The voice pass: 300 seconds, the buttons work, it ends on a lock
# ---------------------------------------------------------------------------
def test_the_voice_pass_lets_the_buttons_work_without_opening_the_gate(personal, gate, monkeypatch):
    sid = _ask_habit()
    _speaker_model(personal, monkeypatch)
    _owner_clip(monkeypatch, "owner")
    _say(personal, "show my mail rules", clip=_clip())
    message = _panels_after(personal, "mail_rules_answer", {"key": f"{sid}:trash:promotions", "yes": True}, gate)
    assert _habit(sid, "promotions", "trash") == "confirmed"
    assert gate.calls == [] and gate.open is False
    assert message["asks"] == []


def test_the_voice_pass_lasts_300_seconds(personal, gate):
    personal.j.rules_pass_until = time.monotonic() + 300
    assert personal.j._rules_pass_live()
    personal.j.rules_pass_until = time.monotonic() - 1
    assert not personal.j._rules_pass_live()


def test_an_expired_voice_pass_asks_windows_hello_again(personal, gate):
    personal.j.rules_pass_until = time.monotonic() - 1
    run(personal, lambda: personal.j.mail_rules_send("mail_rules_open", {}))
    assert len(gate.calls) == 1


def test_the_voice_pass_ends_when_the_windows_screen_locks(personal, gate, monkeypatch):
    personal.j.rules_pass_until = time.monotonic() + 300
    monkeypatch.setattr(winhello, "locked_screen", lambda probe=None: True)
    gate.answer = "unavailable"
    run(personal, lambda: personal.j.mail_rules_send("mail_rules_open", {}))
    assert len(gate.calls) == 1 and personal.j.rules_pass_until == 0.0


def test_the_voice_pass_ends_when_private_items_lock_by_phrase(personal, gate):
    personal.j.rules_pass_until = time.monotonic() + 300
    run(personal, lambda: personal.j.private_reply("lock"))
    assert personal.j.rules_pass_until == 0.0


def test_the_voice_pass_ends_when_the_gate_closes(personal, gate):
    personal.j.rules_pass_until = time.monotonic() + 300
    personal.j._private_changed(False)
    assert personal.j.rules_pass_until == 0.0


def test_a_voice_that_cannot_be_checked_is_not_the_owner(personal, gate, monkeypatch):
    def broken(model):
        raise OSError("no print")
    _speaker_model(personal, monkeypatch)
    _owner_clip(monkeypatch, "owner", load=broken)
    _say(personal, "show my mail rules", clip=_clip())
    assert len(gate.calls) == 1


def test_no_enrolled_print_is_not_the_owner(personal, gate, monkeypatch):
    _speaker_model(personal, monkeypatch)
    _owner_clip(monkeypatch, "owner", load=lambda model: None)
    _say(personal, "show my mail rules", clip=_clip())
    assert len(gate.calls) == 1


def test_no_audio_is_not_the_owner(personal, gate, monkeypatch):
    _speaker_model(personal, monkeypatch)
    _owner_clip(monkeypatch, "owner")
    _say(personal, "show my mail rules", clip=None)
    assert len(gate.calls) == 1


def test_an_open_gate_is_enough_even_with_no_pass(personal, gate):
    gate.open = True
    run(personal, lambda: personal.j.mail_rules_send("mail_rules_open", {}))
    assert personal.j.rules_pass_until == 0.0 and gate.calls == []


# ---------------------------------------------------------------------------
# The HUD: each rule card names its category, Stop says which category, and a lock closes the panel (both pages)
# ---------------------------------------------------------------------------
HUD_PAGES = [Path(__file__).parent.parent / "hud" / "next.html", Path(__file__).parent.parent / "hud" / "index.html"]


@pytest.mark.parametrize("page", HUD_PAGES, ids=lambda p: p.name)
def test_each_rule_card_names_its_category_and_its_stop_button_too(page):
    text = page.read_text(encoding="utf-8")
    assert "const MAIL_CATEGORY_TEXT = { promotions: 'promotions mail', social: 'social mail' };" in text
    assert "function mailCategoryText(category) { return MAIL_CATEGORY_TEXT[category] || 'all mail'; }" in text
    assert "${rule.sender} · ${mailCategoryText(rule.category)} · " in text
    assert "`Stop the ${mailCategoryText(rule.category)} rule for ${rule.sender}`" in text
    assert "innerHTML" not in text[text.index("function renderMailRules(m) {"):text.index("function renderMailRules(m) {") + 2000]


@pytest.mark.parametrize("page", HUD_PAGES, ids=lambda p: p.name)
def test_a_lock_closes_the_rules_popup_and_clears_its_lists(page):
    text = page.read_text(encoding="utf-8")
    body = text[text.index("function closeMailRulesOnLock() {"):]
    body = body[:body.index("}\n}", 0) + 3] if "}\n}" in body else body[:300]
    assert "$('mail-rules-list').replaceChildren();" in body
    assert "$('mail-rules-asks').replaceChildren();" in body
    assert "$('mail-rules-popup').hidden = true;" in body
    assert "if (!open) closeMailRulesOnLock();" in text
