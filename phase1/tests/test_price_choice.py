"""The price source choice (Task 5b): the choice is made once and kept (Zerodha or Google Finance), "use", "switch to"
and "login" are whole-sentence commands, the choice question is asked once ever, the Zerodha sign-in question once a
day on a market day, and no browser opens without a yes or the user's own login command. Brokers, the sheet and the
browser are faked: nothing reaches a broker, Google or a browser."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

import broker_sync
import brokers
import portfolio_alerts
import price_source
import server
import settings
from test_listening import env, run, TIMEOUT   # noqa: F401,E402
from test_google_server import friday_lines    # noqa: F401,E402
from test_portfolio_server import portfolio, watching, tick, ALERT_DAY   # noqa: F401,E402

IST = timezone(timedelta(hours=5, minutes=30))


# ---- the settings: kept across restarts, only the user changes them ----------------------------------------

def test_the_price_choice_is_unset_until_chosen_and_then_kept():
    assert settings.price_broker() == ""
    settings.save_price_broker("zerodha")
    assert settings.price_broker() == "zerodha"
    settings.save_price_broker("google")
    assert settings.price_broker() == "google"


@pytest.mark.parametrize("name", ["upstox", "groww", ""])
def test_only_zerodha_or_google_can_be_the_price_choice(name):
    with pytest.raises(ValueError):
        settings.save_price_broker(name)
    assert settings.price_broker() == ""


def test_the_choice_question_is_asked_once_ever():
    assert settings.price_broker_asked() is False
    settings.mark_price_broker_asked()
    assert settings.price_broker_asked() is True


def test_the_sign_in_question_is_remembered_by_day():
    assert settings.price_signin_day() == ""
    settings.save_price_signin_day("2027-01-01")
    assert settings.price_signin_day() == "2027-01-01"


# ---- the commands: whole sentences only -------------------------------------------------------------------

@pytest.mark.parametrize("text, found", [
    ("use zerodha for prices", ("use", "zerodha")), ("switch to zerodha", ("use", "zerodha")),
    ("switch to google", ("use", "google")), ("use google", ("use", "google")),
    ("switch to upstox", ("use", "upstox")), ("use upstox for prices", ("use", "upstox")),
    ("zerodha prices use karo", ("use", "zerodha")), ("google use karo", ("use", "google")),
    ("Zerodha se prices use करो", None), ("switch to zerodha karo", ("use", "zerodha")),
    ("login zerodha", ("login", "zerodha")), ("sign in zerodha", ("login", "zerodha")),
    ("zerodha login karo", ("login", "zerodha")), ("login upstox", ("login", "upstox")),
    ("what is the zerodha price", None), ("I like the zerodha app", None),
    ("use zerodha app to buy shares", None), ("zerodha login page is slow", None), ("google", None),
])
def test_price_commands_are_whole_sentences(text, found):
    assert broker_sync.price_command(text) == found


# ---- the server ---------------------------------------------------------------------------------------------

@pytest.fixture
def choice(env, portfolio, watching, monkeypatch):
    """A watch is held and the sign-in is faked: `signins` records each sign-in and `token` says a live one exists."""
    state = {"signins": [], "token": False, "fail": None}
    settings._save_preference(settings.PRICE_ASKED_KEY, False)    # the choice question is not asked by the alert tests

    def fake_sign_in(key, open_browser, timeout=None, **kwargs):
        state["signins"].append(key)
        if state["fail"] is not None:
            raise state["fail"]
        open_browser(f"https://{brokers.BROKERS[key].host}/authorize")

    monkeypatch.setattr(brokers, "sign_in", fake_sign_in)
    monkeypatch.setattr(brokers, "has_token", lambda key: state["token"])
    state["opened"] = []
    monkeypatch.setattr(server.webbrowser, "open", lambda url, *a, **k: state["opened"].append(url) or True)
    return state


def say(env, text):
    """One typed turn, then any background sign-in finished in the same loop."""
    async def body():
        await asyncio.wait_for(env.j.handle(text, source="typed"), TIMEOUT)
        if env.j._price_signin_task is not None:
            await asyncio.wait_for(env.j._price_signin_task, TIMEOUT)
    run(env, body)


def test_the_choice_question_is_asked_once_and_names_no_company(env, portfolio, watching, choice):
    tick(env)
    assert env.j.asks.current()["kind"] == "price_broker"
    assert friday_lines(env)[-1] == broker_sync.PRICE_CHOICE_ASK[0]
    assert "BEL" not in friday_lines(env)[-1] and "2500" not in friday_lines(env)[-1]
    say(env, "no")
    assert friday_lines(env)[-1] == broker_sync.CHOICE_NO[0]
    watching["now"] = ALERT_DAY.replace(minute=6)
    env.j._alert_last = None
    tick(env)
    assert env.j.asks.current() is None or env.j.asks.current()["kind"] != "price_broker"
    assert settings.price_broker_asked() is True and settings.price_broker() == ""


def test_use_google_says_what_it_means_and_stops_the_sign_in_question(env, portfolio, watching, choice):
    say(env, "use google")
    assert friday_lines(env)[-1] == broker_sync.PRICE_CHOSEN["google"][0]
    assert "20 minutes" in friday_lines(env)[-1] and settings.price_broker() == "google"
    tick(env)
    assert env.j.asks.current() is None or env.j.asks.current()["kind"] == "price_alert"
    assert choice["signins"] == [] and choice["opened"] == []


def test_the_sign_in_question_is_asked_once_a_day_and_no_opens_nothing(env, portfolio, watching, choice):
    say(env, "use zerodha")
    assert friday_lines(env)[-1] == broker_sync.PRICE_CHOSEN["zerodha"][0]
    assert settings.price_broker() == "zerodha"
    tick(env)
    assert env.j.asks.current()["kind"] == "price_signin"
    assert friday_lines(env)[-1] == broker_sync.SIGNIN_ASK[0]
    assert choice["signins"] == [] and choice["opened"] == []            # no browser before a yes
    say(env, "no")
    assert friday_lines(env)[-1] == broker_sync.SIGNIN_NO[0]
    assert choice["opened"] == []
    watching["now"] = ALERT_DAY.replace(hour=11)
    env.j._alert_last = None
    tick(env)
    assert env.j.asks.current() is None or env.j.asks.current()["kind"] != "price_signin"   # the same day: not asked again


def test_a_yes_opens_the_zerodha_sign_in_once(env, portfolio, watching, choice):
    say(env, "use zerodha")
    tick(env)
    say(env, "yes")
    assert choice["signins"] == ["zerodha"]
    assert broker_sync.SIGNIN_OPENED[0] in friday_lines(env)
    assert choice["opened"] and choice["opened"][0].startswith("https://" + brokers.BROKERS["zerodha"].host)


def test_the_sign_in_question_is_not_asked_on_a_weekend_or_with_a_live_token(env, portfolio, watching, choice):
    say(env, "use zerodha")
    choice["token"] = True
    tick(env)
    assert env.j.asks.current() is None or env.j.asks.current()["kind"] != "price_signin"   # a live token: no question
    choice["token"] = False
    watching["now"] = ALERT_DAY.replace(day=2, month=1, year=2027)        # a Saturday
    watching["nifty"] = watching["now"]
    env.j._alert_last = None
    tick(env)
    assert env.j.asks.current() is None or env.j.asks.current()["kind"] != "price_signin"   # a weekend: no question


def test_login_zerodha_is_the_users_own_command_and_opens_the_page(env, portfolio, choice):
    say(env, "login zerodha")
    assert broker_sync.SIGNIN_OPENED[0] in friday_lines(env)
    assert choice["signins"] == ["zerodha"] and choice["opened"]


def test_switch_to_upstox_changes_nothing_and_says_no_prices(env, portfolio, watching, choice):
    say(env, "switch to upstox")
    assert friday_lines(env)[-1] == broker_sync.UPSTOX_NO[0]
    assert settings.price_broker() == "" and choice["signins"] == [] and choice["opened"] == []


def test_a_near_sentence_is_an_ordinary_request_not_a_choice(env, portfolio, watching, choice, monkeypatch):
    say(env, "I like the zerodha app")
    assert settings.price_broker() == "" and choice["signins"] == []


def test_the_price_choice_survives_a_restart(env, portfolio, watching, choice):
    say(env, "use google")
    assert settings.price_broker() == "google"                          # read from the file, as after a restart
