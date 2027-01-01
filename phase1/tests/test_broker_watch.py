"""Telling when a Zerodha trigger executes. The broker and the clock are faked."""

import asyncio
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import broker_watch      # noqa: E402
import brokers           # noqa: E402
import portfolio_store   # noqa: E402
import private_items     # noqa: E402
import server            # noqa: E402
import settings          # noqa: E402
from brokers import Read   # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402
from test_google_server import friday_lines    # noqa: F401,E402

NOW = datetime(2027, 1, 4, 11, 0)                # a Monday
TODAY = "2027-01-04"


def gtt(id_=1, status="triggered", order="", symbol="BEL", when=f"{TODAY} 10:00:00", reason=""):
    return {"id": id_, "status": status, "updated_at": when, "condition": {"tradingsymbol": symbol},
            "orders": [{"status": order, "status_message": reason}]}


def reads(gtts=(), alerts=()):
    return Read([{"data": list(gtts)}], True), Read([{"alerts": list(alerts)}], True)


def test_due_on_weekdays_in_market_hours_every_five_minutes():
    assert broker_watch.due(NOW, None, 0)
    assert not broker_watch.due(NOW, 100, 399) and broker_watch.due(NOW, 100, 400)
    assert not broker_watch.due(datetime(2027, 1, 4, 9, 14), None, 0)
    assert not broker_watch.due(datetime(2027, 1, 4, 15, 41), None, 0)
    assert not broker_watch.due(datetime(2027, 1, 2, 11, 0), None, 0)


def test_a_trigger_is_told_once_and_its_order_outcome_after_it():
    told = set()
    assert broker_watch.news(*reads([gtt()]), told, TODAY, False) == ["Zerodha: the GTT on BEL triggered."]
    assert broker_watch.news(*reads([gtt()]), told, TODAY, False) == []
    assert broker_watch.news(*reads([gtt(order="COMPLETE")]), told, TODAY, False) == [
        "Zerodha: the GTT order for BEL completed."]
    assert broker_watch.news(*reads([gtt(order="COMPLETE")]), told, TODAY, False) == []
    assert broker_watch.news(*reads([gtt(2, order="REJECTED", reason="margin short", symbol="A")]), told, TODAY,
                             False) == ["Zerodha: the GTT on A triggered.",
                                        "Zerodha: the GTT order for A was rejected: margin short."]


def test_untriggered_and_old_ones_are_not_told():
    got = broker_watch.news(*reads([gtt(status="active"), gtt(2, when="2027-01-01 10:00:00")]), set(), TODAY, False)
    assert got == []


def test_a_triggered_alert_is_told_once_per_trigger():
    alert = {"uuid": "u", "alert_count": 1, "updated_at": f"{TODAY} 10:00:00", "lhs_tradingsymbol": "BEL"}
    told = set()
    assert broker_watch.news(*reads(alerts=[alert]), told, TODAY, False) == ["Zerodha: the alert on BEL triggered."]
    assert broker_watch.news(*reads(alerts=[alert]), told, TODAY, False) == []
    assert broker_watch.news(*reads(alerts=[{**alert, "alert_count": 0}]), set(), TODAY, False) == []


def test_odd_items_are_skipped():
    assert broker_watch.news(*reads([{"status": "triggered"}], [{"alert_count": "x"}]), set(), TODAY, False) == []


@pytest.fixture
def watched(env, monkeypatch):
    state = {"env": env, "unlocked": True, "token": True, "speech": [], "read": [], "gtts": [gtt()], "asked": 0}
    monkeypatch.setattr(settings, "is_personal", lambda: True)
    monkeypatch.setattr(private_items.GATE, "unlocked", lambda: state["unlocked"])
    monkeypatch.setattr(brokers, "has_token", lambda key: state["token"])
    monkeypatch.setattr(env.j, "speak_reply", lambda text, *a, **k: state["speech"].append(text))
    monkeypatch.setattr(portfolio_store, "holdings", lambda: [])

    def fake_read(key, topic, open_browser, **kwargs):
        state["read"].append(topic)
        return reads(state["gtts"])[0] if topic == "gtt" else reads()[1]

    monkeypatch.setattr(brokers, "fetch_read", fake_read)
    return state


def step(state, mono, now=NOW):
    run(state["env"], lambda: asyncio.wait_for(state["env"].j._trigger_step(now=now, mono=mono), TIMEOUT))


LINE = "Zerodha: the GTT on BEL triggered."


def test_the_server_reads_and_says_it_once(watched):
    step(watched, 1000)
    step(watched, 1400)
    assert watched["read"] == ["gtt", "alerts"] * 2
    assert friday_lines(watched["env"]) == [LINE] and watched["speech"] == [LINE]


def test_locked_says_only_that_there_is_news_and_the_details_follow(watched):
    watched["unlocked"] = False
    step(watched, 1000)
    assert friday_lines(watched["env"]) == ["Zerodha has an update on your triggers."]
    watched["unlocked"] = True
    step(watched, 1001)
    assert friday_lines(watched["env"])[-1] == LINE


def test_silent_shows_and_does_not_speak(watched):
    settings.save_broker_reply("silent")
    step(watched, 1000)
    assert friday_lines(watched["env"]) == [LINE] and watched["speech"] == []


@pytest.mark.parametrize("off", ["switch", "token", "work", "weekend"])
def test_nothing_is_read(watched, monkeypatch, off):
    now = NOW
    if off == "switch":
        settings.save_trigger_news(False)
    elif off == "token":
        watched["token"] = False
    elif off == "work":
        monkeypatch.setattr(settings, "is_personal", lambda: False)
    else:
        now = datetime(2027, 1, 2, 11, 0)
    step(watched, 1000, now)
    assert watched["read"] == []


def test_the_sign_in_is_asked_once_a_day_when_zerodha_holdings_are_synced(watched, monkeypatch):
    watched["token"] = False
    step(watched, 1000)
    assert friday_lines(watched["env"]) == []          # no Zerodha holdings: never asked
    holding = type("H", (), {"account": "Zerodha"})()
    monkeypatch.setattr(portfolio_store, "holdings", lambda: [holding])
    monkeypatch.setattr(server.Friday, "_can_ask", lambda self: True)
    step(watched, 2000)
    step(watched, 3000)
    assert friday_lines(watched["env"]) == ["Shall I open the Zerodha sign-in to watch your triggers today?"]
    assert watched["env"].j.asks.current() is None or watched["env"].j.asks.current()["kind"] == "price_signin"


def test_one_pass_falls_after_the_close_so_a_last_minute_trigger_is_told():
    assert broker_watch.due(datetime(2027, 1, 4, 15, 32), 0, 300)


def test_the_sign_in_question_is_not_spoken_when_silent(watched, monkeypatch):
    watched["token"] = False
    settings.save_broker_reply("silent")
    monkeypatch.setattr(portfolio_store, "holdings", lambda: [type("H", (), {"account": "Zerodha"})()])
    monkeypatch.setattr(server.Friday, "_can_ask", lambda self: True)
    step(watched, 1000)
    assert friday_lines(watched["env"]) == ["Shall I open the Zerodha sign-in to watch your triggers today?"]
    assert watched["speech"] == []
