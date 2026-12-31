"""Sync Upstox or Zerodha in the server: the Hello check at the request and at the yes, a reply at once while the
sign-in runs in the background, one sign-in at a time, the result as a private line (never an announcement), nothing
saved before a yes, one backup after a save, and no speech while muted or paused. The broker, the quote sheet and the
store are faked: nothing reaches a broker, Google or a browser."""

import asyncio
import sys
import threading
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import brokers          # noqa: E402
import broker_sync      # noqa: E402
import conversations    # noqa: E402
import portfolio_backup  # noqa: E402
import portfolio_store  # noqa: E402
import private_items    # noqa: E402
import server           # noqa: E402
import settings         # noqa: E402
from brokers import Row  # noqa: E402
from instruments import Instrument  # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402
from test_google_server import friday_lines   # noqa: F401,E402
from test_portfolio_server import portfolio   # noqa: F401,E402
import quotes           # noqa: E402

BEL = Instrument("", "NSE:BEL", "Bharat Electronics")
ROWS = [Row(isin="INE000000001", symbol="NSE:BEL", company="Bharat Electronics", quantity=Decimal("10"),
            t1=Decimal(0), pledged=Decimal(0), average=Decimal("2600"))]


@pytest.fixture
def synced(env, portfolio, monkeypatch):
    """Personal computer, unlocked, the broker's read faked. `state` records each read and browser open."""
    state = {"reads": [], "opened": [], "rows": ROWS, "error": None, "gate": None, "speech": []}
    monkeypatch.setattr(settings, "is_personal", lambda: True)
    monkeypatch.setattr(private_items.GATE, "unlocked", lambda: state.get("unlocked", True))
    monkeypatch.setattr(server.Friday, "speak_reply", lambda self, text: state["speech"].append(text))
    monkeypatch.setattr(brokers, "has_token", lambda key: False)

    def fake_fetch(key, open_browser, timeout=None, **kwargs):
        state["reads"].append(key)
        if state["gate"] is not None:
            state["gate"].wait(5)
        if state["error"] is not None:
            raise state["error"]
        return state["rows"]

    monkeypatch.setattr(brokers, "fetch_holdings", fake_fetch)
    monkeypatch.setattr(portfolio_store, "sheet_id", lambda: "sheet-test")
    monkeypatch.setattr(quotes, "get", lambda symbols, sheet_id, now=None: {})   # no company name needed here
    return state


def sync_turn(state, text):
    """One turn, then the background sign-in (if any) finished in the same loop."""
    async def body():
        env_j = state["env"].j
        await asyncio.wait_for(env_j.handle(text, source="typed"), TIMEOUT)
        if env_j._broker_task is not None:
            await asyncio.wait_for(env_j._broker_task, TIMEOUT)
    run(state["env"], body)


@pytest.fixture
def turn(env, synced):
    synced["env"] = env
    return lambda text: sync_turn(synced, text)


def held():
    return [(h.account, h.symbol, str(h.quantity)) for h in portfolio_store.holdings()]


@pytest.mark.parametrize("sentence, key", [
    ("sync upstox", "upstox"), ("upstox sync", "upstox"), ("upstox sync karo", "upstox"),
    ("अपस्टॉक्स सिंक करो", "upstox"), ("sync zerodha", "zerodha"), ("zerodha sync karo", "zerodha"),
])
def test_sentences_name_the_broker(sentence, key):
    assert broker_sync.sync_command(sentence) == key


@pytest.mark.parametrize("sentence", ["sync", "sync groww", "upstox buy 10 shares", "tell me about upstox"])
def test_other_sentences_are_not_a_sync(sentence):
    assert broker_sync.sync_command(sentence) is None


def test_locked_opens_no_browser(turn, synced, monkeypatch):
    synced["unlocked"] = False
    monkeypatch.setattr(private_items.GATE, "unlock", lambda prompt: "cancelled")
    turn("sync upstox")
    assert synced["reads"] == [] and synced["opened"] == []
    assert "Sign in" not in friday_lines(synced["env"])[-1]


def test_reply_does_not_wait_for_sign_in(turn, synced):
    gate = threading.Event()
    synced["gate"] = gate
    env = synced["env"]
    async def body():
        await asyncio.wait_for(env.j.handle("sync upstox", source="typed"), TIMEOUT)
        assert env.j._broker_task is not None and not env.j._broker_task.done()   # the turn ended, sign-in still on
        gate.set()
        await asyncio.wait_for(env.j._broker_task, TIMEOUT)
    run(env, body)
    assert "Sign in on the Upstox page I opened." in friday_lines(env)


def test_nothing_saved_before_yes(turn, synced):
    turn("sync upstox")
    assert held() == []
    assert synced["env"].j.asks.current()["kind"] == "broker_save"


def test_result_lines_are_private(turn, synced, monkeypatch):
    stored = []
    monkeypatch.setattr(conversations, "append", lambda turn, **kwargs: stored.append(turn))
    turn("sync upstox")
    assert synced["env"].j.announcements == []
    assert not any("holdings." in t.get("text", "") for t in stored)     # the result line is never stored
    assert any("Upstox: 1 holdings." in line or "Upstox: 1 holding" in line for line in friday_lines(synced["env"]))


def test_second_sync_while_waiting_starts_nothing(turn, synced):
    gate = threading.Event()
    synced["gate"] = gate
    env = synced["env"]

    async def body():
        await asyncio.wait_for(env.j.handle("sync upstox", source="typed"), TIMEOUT)
        await asyncio.wait_for(env.j.handle("sync upstox", source="typed"), TIMEOUT)
        gate.set()
        await asyncio.wait_for(env.j._broker_task, TIMEOUT)
    run(env, body)
    assert synced["reads"] == ["upstox"]
    assert "still" in " ".join(friday_lines(env))


def test_timeout_line(turn, synced):
    synced["error"] = brokers.BrokerError("callback timeout")
    turn("sync upstox")
    assert "five minutes" in friday_lines(synced["env"])[-1]
    assert held() == []


def test_duplicate_question_before_save(turn, synced):
    portfolio_store.set_holding(BEL, "1234", 5)
    turn("sync upstox")
    env = synced["env"]
    assert env.j.asks.current()["kind"] == "broker_duplicate"
    assert friday_lines(env)[-1] == "Is account 1234 your Upstox account?"
    turn("yes")
    assert env.j.asks.current()["kind"] == "broker_save"
    turn("yes")
    assert ("Upstox", "NSE:BEL", "10") in held()
    assert ("1234", "NSE:BEL", "5") not in held()


def test_yes_saves_once_and_backs_up_once(turn, synced, monkeypatch):
    backups = []
    monkeypatch.setattr(portfolio_backup, "backup", lambda: backups.append(1) or ("saved", portfolio_backup.SAVED_TEXT))
    turn("sync upstox")
    turn("yes")
    assert held() == [("Upstox", "NSE:BEL", "10")]
    assert backups == [1]
    assert portfolio_store.synced_at("Upstox") != ""


def test_no_drops_nothing(turn, synced):
    portfolio_store.set_holding(BEL, "1234", 5)
    turn("sync upstox")
    turn("no")
    assert ("1234", "NSE:BEL", "5") in held()
    assert ("Upstox", "NSE:BEL", "10") not in held()


def test_muted_result_is_shown_not_spoken(turn, synced):
    env = synced["env"]
    env.j.muted = True
    turn("sync upstox")
    assert friday_lines(env)[-1].startswith("Upstox")
    assert synced["speech"] == []


def test_not_personal_is_not_a_sync(turn, synced, monkeypatch):
    monkeypatch.setattr(settings, "is_personal", lambda: False)
    turn("sync upstox")
    assert synced["reads"] == []


def test_the_result_never_goes_to_announcements(turn, synced):
    turn("sync upstox")
    assert synced["env"].j.announcements == []


def test_gate_locked_when_rows_arrive_says_unlock_and_saves_nothing(turn, synced, monkeypatch):
    def lock_during_sign_in(key, open_browser, timeout=None, **kwargs):
        synced["reads"].append(key)
        synced["unlocked"] = False          # the private items lock again while the sign-in was open
        return synced["rows"]
    turn_env = synced["env"]
    monkeypatch.setattr(brokers, "fetch_holdings", lock_during_sign_in)
    turn("sync upstox")
    line = friday_lines(turn_env)[-1]
    assert "unlock" in line.lower() and "sync upstox" in line
    assert not any(ch.isdigit() for ch in line) and "BEL" not in line and "Bharat" not in line
    assert turn_env.j.asks.current() is None and held() == []


def test_store_error_in_the_background_says_sync_stopped(turn, synced, monkeypatch):
    def broken():
        raise portfolio_store.StoreError("store unreadable")
    real_holdings = portfolio_store.holdings
    monkeypatch.setattr(portfolio_store, "holdings", broken)
    turn("sync upstox")
    assert "sync stopped" in friday_lines(synced["env"])[-1]
    monkeypatch.setattr(portfolio_store, "holdings", real_holdings)
    assert held() == []


def test_yes_removes_only_the_asked_account(turn, synced):
    portfolio_store.set_holding(BEL, "1234", 5)
    portfolio_store.set_holding(BEL, "5678", 7)
    turn("sync upstox")
    env = synced["env"]
    assert friday_lines(env)[-1] == "Is account 1234 your Upstox account?"
    turn("yes")
    assert "1234" in friday_lines(env)[-1] and "removed" in friday_lines(env)[-1]
    turn("yes")
    kept = {(h.account, h.symbol) for h in portfolio_store.holdings()}
    assert ("1234", "NSE:BEL") not in kept and ("5678", "NSE:BEL") in kept


def test_server_imports_webbrowser_for_the_sign_in():
    import webbrowser
    assert server.webbrowser is webbrowser
