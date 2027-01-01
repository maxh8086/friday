"""Broker reads in the server (plan item P.6). The broker, the picker and the voice print are faked."""

import asyncio
import sys
import threading
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import broker_ask      # noqa: E402
import broker_sync     # noqa: E402
import brokers         # noqa: E402
import conversations   # noqa: E402
import private_items   # noqa: E402
import server          # noqa: E402
import settings        # noqa: E402
import speakers        # noqa: E402
from broker_ask import Ask   # noqa: E402
from brokers import Read     # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402
from test_google_server import friday_lines    # noqa: F401,E402
from test_portfolio_server import portfolio    # noqa: F401,E402

FUNDS = Read([{"status": "success", "data": {"equity": {"available_margin": 100, "used_margin": 7}}}], True)
TOTAL = "Upstox: ₹100.00 available, ₹7.00 margin used."
MIXED = Read([{"status": "success", "data": [
    {"fund": name, "quantity": 1, "last_price": price, "pnl": 1} for name, price in
    (("Alpha", 400), ("Beta", 300), ("Gamma", 200), ("Delta", 100))]}], True)


@pytest.fixture
def broker(env, portfolio, monkeypatch):
    state = {"env": env, "ask": Ask("funds", "upstox"), "picked": [], "reads": [], "read": FUNDS, "error": None,
             "speech": [], "unlocked": True, "tokens": set(), "gate": None, "hello": "verified"}
    monkeypatch.setattr(settings, "is_personal", lambda: True)
    monkeypatch.setattr(private_items.GATE, "unlocked", lambda: state["unlocked"])

    def unlock(prompt):
        state["unlocked"] = state["hello"] == "verified"
        return state["hello"]

    monkeypatch.setattr(private_items.GATE, "unlock", unlock)
    monkeypatch.setattr(env.j, "speak_reply", lambda text, *a, **k: state["speech"].append(text))
    monkeypatch.setattr(brokers, "has_token", lambda key: key in state["tokens"])

    def fake_pick(text):
        state["picked"].append(text)
        return state["ask"]

    monkeypatch.setattr(broker_ask, "pick", fake_pick)

    def fake_read(key, topic, open_browser, **kwargs):
        state["reads"].append((key, topic, kwargs.get("status"), kwargs.get("name")))
        if state["gate"] is not None:
            state["gate"].wait(5)
        if state["error"] is not None:
            raise state["error"]
        return state["read"]

    monkeypatch.setattr(brokers, "fetch_read", fake_read)
    return state


def turn(state, *texts):
    async def body():
        j = state["env"].j
        for text in texts:
            await asyncio.wait_for(j.handle(text, source="typed"), TIMEOUT)
        if j._broker_task is not None:
            await asyncio.wait_for(j._broker_task, TIMEOUT)
    run(state["env"], body)


def lines(state):
    return friday_lines(state["env"])


def stored():
    return str(conversations.current().get("turns") or [])


def test_a_picked_read_is_shown_and_spoken_and_kept_nowhere(broker):
    turn(broker, "upstox funds")
    assert broker["reads"] == [("upstox", "funds", "open", "")]
    assert lines(broker)[-1] == TOTAL and TOTAL in broker["speech"]
    assert broker["speech"][0] == "Sign in on the Upstox page I opened."
    assert "100.00" not in stored() and "upstox funds" not in stored()
    log = server.LOG_FILE.read_text(encoding="utf-8") if server.LOG_FILE.exists() else ""
    assert "upstox funds" not in log and "100.00" not in log


@pytest.mark.parametrize("style, spoken_rows", [("full", 3), ("short", 0)])
def test_full_says_three_rows_and_short_only_the_total(broker, style, spoken_rows):
    broker["ask"], broker["read"] = Ask("mf_holdings", "upstox"), MIXED
    settings.save_broker_reply(style)
    turn(broker, "upstox mutual fund")
    said = broker["speech"][-1]
    assert said.startswith("Upstox mutual funds: value ₹1,000.00")
    assert sum(name in said for name in ("Alpha", "Beta", "Gamma", "Delta")) == spoken_rows
    assert all(name in lines(broker)[-1] for name in ("Alpha", "Beta", "Gamma", "Delta"))


@pytest.mark.parametrize("text, saved", [("upstox funds silent", "full"), ("upstox funds", "silent")])
def test_silent_speaks_nothing_and_shows_everything(broker, text, saved):
    settings.save_broker_reply(saved)
    turn(broker, text)
    assert broker["speech"] == [] and lines(broker)[-1] == TOTAL
    assert broker["picked"] == ["upstox funds"]


@pytest.mark.parametrize("sentence, check", [
    ("broker replies short", lambda: settings.broker_reply() == "short"),
    ("silent in office hours", lambda: settings.office_hours()[0] is True),
    ("silent when others are here", lambda: settings.silent_with_others() is True),
])
def test_voice_commands_change_the_settings(broker, sentence, check):
    turn(broker, sentence)
    assert check() and broker["picked"] == [] and broker["reads"] == []


def test_locked_asks_for_hello_and_a_refusal_reads_nothing(broker):
    broker["unlocked"], broker["hello"] = False, "cancelled"
    turn(broker, "upstox funds")
    assert broker["reads"] == [] and lines(broker)[-1] == private_items.reply("unlock", "cancelled", False)


def test_locked_again_during_the_sign_in_says_nothing_from_the_data(broker):
    def lock_then_read(key, topic, open_browser, **kwargs):
        broker["unlocked"] = False
        return FUNDS
    brokers.fetch_read = lock_then_read          # restored by the fixture's monkeypatch
    turn(broker, "upstox funds")
    assert "100.00" not in " ".join(lines(broker) + broker["speech"])
    assert "Unlock private items" in lines(broker)[-1]


def test_a_change_is_refused_only_when_a_broker_is_named(broker):
    broker["ask"] = Ask("change", "zerodha")
    turn(broker, "cancel my zerodha order")
    assert lines(broker)[-1] == "I can only read your broker account." and broker["reads"] == []
    broker["ask"] = Ask("change", "any")
    turn(broker, "cancel my medicine order")
    assert lines(broker)[-1] != "I can only read your broker account." and broker["reads"] == []


@pytest.mark.parametrize("sentence", ["price alerts", "sync upstox", "use zerodha",
                                      "I have 50 BEL shares in my upstox account", "remember that my balance is fine",
                                      "what is the weather"])
def test_other_requests_never_reach_the_picker(broker, monkeypatch, sentence):
    async def fake_request(self, key, hindi):
        return "syncing"
    monkeypatch.setattr(server.Friday, "_broker_request", fake_request)
    turn(broker, sentence)
    assert broker["picked"] == []


def test_not_a_broker_question_goes_on_as_usual(broker):
    broker["ask"] = None
    turn(broker, "what does margin mean")
    assert broker["picked"] == ["what does margin mean"] and broker["reads"] == []


@pytest.mark.parametrize("answer, sentence, want", [
    ("skipped", "upstox funds", "I can't work out which broker read you mean right now."),
    (Ask("funds", "any"), "my balance", "Say which: Upstox or Zerodha."),
    (Ask("ipos", "zerodha"), "zerodha ipo", "Zerodha has no IPOs here. Ask about Upstox."),
])
def test_lines_when_nothing_can_be_read(broker, answer, sentence, want):
    broker["ask"] = answer
    turn(broker, sentence)
    assert lines(broker)[-1] == want and broker["reads"] == []


def test_other_wordings_off_says_so_only_for_a_named_broker(broker):
    settings.save_understand_wordings(False)
    turn(broker, "upstox funds")
    assert "Understand other wordings" in lines(broker)[-1] and broker["picked"] == []


def test_upcoming_ipos_are_asked_as_upcoming(broker):
    broker["ask"], broker["read"] = Ask("ipos", "any"), Read([{"data": []}], True)
    turn(broker, "upcoming ipo")
    assert broker["reads"] == [("upstox", "ipos", "upcoming", "")]
    assert lines(broker)[-1] == "Upstox: no upcoming IPOs."


def test_a_second_request_waits_for_the_first(broker):
    broker["gate"] = threading.Event()

    async def body():
        j = broker["env"].j
        await asyncio.wait_for(j.handle("upstox funds", source="typed"), TIMEOUT)
        await asyncio.wait_for(j.handle("upstox funds", source="typed"), TIMEOUT)
        broker["gate"].set()
        await asyncio.wait_for(j._broker_task, TIMEOUT)
    run(broker["env"], body)
    assert len(broker["reads"]) == 1
    assert any("still" in line for line in lines(broker))


def test_the_answer_waits_until_friday_is_free(broker):
    async def body():
        j = broker["env"].j
        await asyncio.wait_for(j.handle("upstox funds", source="typed"), TIMEOUT)
        j.busy = True
        await asyncio.sleep(0.3)
        assert TOTAL not in broker["speech"]
        j.busy = False
        await asyncio.wait_for(j._broker_task, TIMEOUT)
    run(broker["env"], body)
    assert TOTAL in broker["speech"]


@pytest.mark.parametrize("error, read, want", [
    (brokers.BrokerError("tools/call"), FUNDS, "Upstox stopped at step tools/call."),
    (brokers.BrokerError("callback timeout"), FUNDS, "Upstox sign-in wasn't finished in five minutes."),
    (None, Read([{"odd": 1}], True), "Upstox sent something I couldn't read."),
])
def test_failures_are_said(broker, error, read, want):
    broker["error"], broker["read"] = error, read
    turn(broker, "upstox funds")
    assert lines(broker)[-1] == want


def test_a_work_computer_never_asks_the_picker(broker, monkeypatch):
    monkeypatch.setattr(settings, "is_personal", lambda: False)
    turn(broker, "upstox funds")
    assert broker["picked"] == [] and broker["reads"] == []


@pytest.mark.parametrize("score, seconds, saved, silent", [
    (0.1, 2.0, True, True), (0.6, 2.0, True, False), (0.1, 0.4, True, False), (0.1, 2.0, False, False),
])
def test_another_voice_heard_makes_replies_silent(broker, monkeypatch, score, seconds, saved, silent):
    settings.save_silent_with_others(True)
    print_ = np.array([1.0, 0.0])
    monkeypatch.setattr(speakers, "load", lambda model: print_ if saved else None)
    j = broker["env"].j
    monkeypatch.setattr(j, "_speaker_embedder",
                        lambda: lambda audio, rate: np.array([score, (1 - score * score) ** 0.5]))
    audio = np.full(int(seconds * server.talk.SAMPLE_RATE), 0.2, dtype=np.float32)
    j._note_voice(audio)
    turn(broker, "upstox funds")
    assert (broker["speech"] == []) is silent


def test_the_settings_message_and_the_screen_save_carry_the_broker_settings(env):
    message = env.j.settings_message()
    assert (message["broker_reply"], message["silent_with_others"], message["trigger_news"]) == ("full", False, True)
    assert message["office_hours"] == {"on": False, "start": "09:00", "end": "18:00"}
    env.j._save_broker_settings({"broker_reply": "short", "silent_with_others": True, "trigger_news": False,
                                 "office_hours": {"on": True, "start": "10:00", "end": "19:00"}})
    assert settings.broker_reply() == "short" and settings.silent_with_others() is True
    assert settings.trigger_news() is False and settings.office_hours() == (True, "10:00", "19:00")
    env.j._save_broker_settings({"broker_reply": "loud", "office_hours": {"on": True, "start": "9", "end": "x"}})
    env.j._save_broker_settings({"office_hours": "yes"})
    assert settings.broker_reply() == "short" and settings.office_hours() == (True, "10:00", "19:00")


@pytest.mark.parametrize("page", ["index.html", "next.html"])
def test_both_screens_have_the_broker_controls_hidden_until_personal(page):
    html = (Path(__file__).parent.parent / "hud" / page).read_text(encoding="utf-8")
    for control in ("set-broker-reply", "set-office-hours", "set-office-start", "set-office-end",
                    "set-silent-others", "set-trigger-news"):
        assert f'id="{control}"' in html and f"$('{control}')" in html
    assert "data-personal-only hidden" in html and "[data-personal-only]" in html


def test_the_profile_never_hides_or_shows_a_settings_tab_box():
    """next.html's tabs use a box's own `hidden`: the profile must hide the controls inside the box, not the box."""
    html = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    assert 'class="box" data-personal-only' not in html


def test_office_times_and_trigger_news_are_set_by_voice(broker):
    turn(broker, "office hours 10 to 7")
    assert settings.office_hours() == (True, "10:00", "19:00") and "10:00" in lines(broker)[-1]
    turn(broker, "trigger news off")
    assert settings.trigger_news() is False
    turn(broker, "trigger news on")
    assert settings.trigger_news() is True and broker["picked"] == []


@pytest.mark.parametrize("sentence", ["broker replies short", "silent in office hours", "office hours 10 to 7",
                                      "silent when others are here", "trigger news off"])
def test_a_voice_change_says_it_can_be_changed_in_settings(broker, sentence):
    turn(broker, sentence)
    assert lines(broker)[-1].endswith(" You can also change this in Settings, under Broker answers.")


@pytest.mark.parametrize("change", ["locked", "silent"])
def test_lock_and_reply_type_are_checked_again_just_before_speaking(broker, change):
    async def body():
        j = broker["env"].j
        await asyncio.wait_for(j.handle("upstox funds", source="typed"), TIMEOUT)
        j.busy = True
        await asyncio.sleep(0.5)
        if change == "locked":
            broker["unlocked"] = False
        else:
            settings.save_broker_reply("silent")
        j.busy = False
        await asyncio.wait_for(j._broker_task, TIMEOUT)
    run(broker["env"], body)
    assert TOTAL not in broker["speech"]


def test_a_read_does_not_open_a_second_zerodha_sign_in(broker):
    broker["ask"] = Ask("funds", "zerodha")

    async def body():
        j = broker["env"].j
        j._price_signin_task = asyncio.create_task(asyncio.sleep(0.5))
        await asyncio.wait_for(j.handle("zerodha funds", source="typed"), TIMEOUT)
        assert j._broker_task is None
        await j._price_signin_task
    run(broker["env"], body)
    assert broker["reads"] == [] and lines(broker)[-1] == broker_sync.SIGNIN_PENDING[0]


def test_login_zerodha_waits_while_a_read_is_signing_in(broker):
    async def body():
        j = broker["env"].j
        j._broker_task, j._signing_in = asyncio.create_task(asyncio.sleep(0.2)), {"zerodha"}
        assert await j._price_signin_now(False) == broker_sync.SIGNIN_PENDING[0]
        assert j._price_signin_task is None
        await j._broker_task
    run(broker["env"], body)
