"""Company news in the server: the news lines and summaries through the price alerts' private question, links on the
screen but never spoken, Economic Times only with private items open and never spoken, nothing read for a guest, no
company name in the log, and the question about an unclear filing (Claude, ChatGPT or self). Every feed, model and
Claude call is faked: nothing here reaches the network, Google or llama-server."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

import pytest

import brain
import hindi
import news_escalate
import news_feeds
import news_store
import news_watch
import portfolio_alerts
import portfolio_store
import private_items
import settings
from instruments import Instrument
from news_feeds import FeedError, Item
from portfolio_store import Holding
from test_listening import env, run, TIMEOUT   # noqa: F401  (the server fixture and its runner)
from test_google_server import ask, friday_lines   # noqa: F401

IST = timezone(timedelta(hours=5, minutes=30))
LINK = "https://nsearchives.nseindia.com/corporate/EXAMPLE_01012027073415_Filing.pdf"
ET_LINK = "https://economictimes.indiatimes.com/markets/stocks/news/example.cms"
NEWS = {"kind": "news", "symbol": "NSE:EXAMPLE", "name": "Example Industries Limited",
        "line": "Example Industries Limited: Dividend. Dividend of Rs 2 per share (NSE, 10:00).", "link": LINK,
        "level": None, "price": None, "time": "10:00", "unclear": False, "filing": "", "asked": False, "full_after": ""}
SUMMARY = {"kind": "news_summary", "which": "evening", "line": "Company news for today. Example ...",
           "links": ["https://example.com/one.pdf", "https://example.com/two.pdf"], "level": None, "price": None,
           "time": "18:31", "asked": False, "full_after": ""}


# --- the wording and the command words (pure) ---

def test_news_full_text_is_the_line_and_summary_links_are_listed():
    assert portfolio_alerts.full_text([NEWS], False) == NEWS["line"]
    assert portfolio_alerts.links([NEWS, SUMMARY]) == [LINK, "https://example.com/one.pdf", "https://example.com/two.pdf"]


def test_news_short_text_names_the_company_and_the_summary_has_no_name():
    assert portfolio_alerts.short_text([NEWS], False) == "Example Industries Limited has company news."
    assert portfolio_alerts.short_text([SUMMARY], False) == "Your company news summary is ready."
    assert any("\u0900" <= ch <= "\u097f" for ch in portfolio_alerts.short_text([NEWS], True))


def test_company_news_command_words():
    assert portfolio_alerts.command("company news")
    assert portfolio_alerts.command("portfolio news")
    assert portfolio_alerts.command("company news batao")


def test_unclear_scan_says_the_scan_line():
    scan = dict(NEWS, unclear=True, filing="")
    assert news_escalate.SCAN_LINE in portfolio_alerts.full_text([scan], False)


# --- the server ---

@pytest.fixture
def alerts(monkeypatch):
    """The alert state kept in memory, no watches or levels, a fixed clock, a personal computer."""
    state = {"alerts": {"fired": [], "waiting": [], "closed_on": "", "unavailable_on": ""},
             "now": datetime(2027, 1, 5, 10, 0, tzinfo=IST)}
    monkeypatch.setattr(portfolio_store, "alert_state", lambda: __import__("json").loads(__import__("json").dumps(state["alerts"])))
    monkeypatch.setattr(portfolio_store, "save_alert_state", lambda new: state.update(alerts=new))
    monkeypatch.setattr(portfolio_store, "watches", lambda: {})
    monkeypatch.setattr(portfolio_store, "levels", lambda: {})
    monkeypatch.setattr(portfolio_alerts, "now", lambda: state["now"])
    monkeypatch.setattr(settings, "is_personal", lambda: True)
    monkeypatch.setattr(settings, "listen_language", lambda: "en")
    return state


@pytest.fixture
def gate(monkeypatch):
    """The private items gate: open or closed by the test; unlock answers with the result the test sets."""
    state = {"open": True, "result": "verified", "calls": 0}
    monkeypatch.setattr(private_items.GATE, "unlocked", lambda: state["open"])

    def fake_unlock(prompt):
        state["calls"] += 1
        if state["result"] == "verified":
            state["open"] = True
        return state["result"]
    monkeypatch.setattr(private_items.GATE, "unlock", fake_unlock)
    return state


def test_news_is_asked_without_naming_a_company(env, alerts, gate):
    alerts["alerts"]["waiting"] = [dict(NEWS, asked=False, full_after="")]
    run(env, lambda: env.j._alert_tick())
    said = friday_lines(env)
    assert said[-1] == hindi.plain_stops(portfolio_alerts.ASK[0])
    assert not any("Example Industries" in line for line in said)


def test_yes_tells_news_links_not_spoken(env, alerts, gate):
    alerts["alerts"]["waiting"] = [dict(NEWS, asked=True, full_after="")]
    spoken, shown = env.j._alerts_tell("full", False)
    assert NEWS["line"] == spoken
    assert LINK not in spoken
    assert LINK in shown


def test_locked_shows_nothing(env, alerts, gate):
    gate["open"], gate["result"] = False, "cancelled"
    alerts["alerts"]["waiting"] = [dict(NEWS, asked=True, full_after="")]
    reply, shown, ask_id = run(env, lambda: env.j._alerts_now(False))
    assert "Example Industries" not in reply
    assert shown is None and ask_id is None
    assert alerts["alerts"]["waiting"] != []          # nothing was told, so nothing was removed


def test_et_is_never_spoken_and_is_shown_with_its_link(env, alerts, gate, monkeypatch):
    spoken = []
    env.j.speak_reply = spoken.append
    et = {"symbol": "NSE:EXAMPLE", "name": "Example Industries Limited", "source": "et", "category": "",
          "level": "news", "line": "Example Industries Limited: News. Order win (Economic Times, 10:00).",
          "link": ET_LINK, "at": "2027-01-05T10:00:00+05:30"}
    store = news_store._empty()
    store["items"].append(et)
    monkeypatch.setattr(news_store, "load", lambda: store)
    monkeypatch.setattr(news_store, "save", lambda state: None)
    monkeypatch.setattr(news_watch, "poll", lambda *args, **kwargs: [])
    alerts["now"] = datetime(2027, 1, 5, 18, 31, tzinfo=IST)
    run(env, lambda: env.j._news_tick())
    assert spoken == []
    said = friday_lines(env)
    assert any("Order win" in line and ET_LINK in line for line in said)
    assert store["done"]["et"] == "2027-01-05"


def test_et_waits_while_locked(env, alerts, gate, monkeypatch):
    gate["open"] = False
    store = news_store._empty()
    store["items"].append({"symbol": "NSE:EXAMPLE", "name": "Example Industries Limited", "source": "et",
                           "category": "", "level": "news", "line": "Example Industries Limited: News. x (Economic Times, 10:00).",
                           "link": ET_LINK, "at": "2027-01-05T10:00:00+05:30"})
    monkeypatch.setattr(news_store, "load", lambda: store)
    monkeypatch.setattr(news_store, "save", lambda state: None)
    monkeypatch.setattr(news_watch, "poll", lambda *args, **kwargs: [])
    alerts["now"] = datetime(2027, 1, 5, 18, 31, tzinfo=IST)
    run(env, lambda: env.j._news_tick())
    assert not any(ET_LINK in line for line in friday_lines(env))
    assert "done" not in store or store["done"].get("et", "") == ""


def test_guest_profile_downloads_nothing(env, alerts, gate, monkeypatch):
    monkeypatch.setattr(settings, "is_personal", lambda: False)
    calls = []
    monkeypatch.setattr(news_feeds, "read", lambda source, fetch=None: calls.append(source) or [])
    run(env, lambda: env.j._news_tick())
    assert calls == []


def test_logs_name_no_company(env, alerts, gate, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="friday.news")
    holding = Holding("1234", "INE000000001", "NSE:EXAMPLE", "Example Industries Limited", "5", "2027-01-05")
    monkeypatch.setattr(portfolio_store, "holdings", lambda: [holding])
    monkeypatch.setattr(portfolio_store, "followed", lambda: [])
    monkeypatch.setattr(portfolio_store, "known", lambda: [Instrument("INE000000001", "NSE:EXAMPLE",
                                                                       "Example Industries Limited")])
    feeds = {"nse": FeedError("cut off"),
             "nse_actions": [],
             "et": [Item("et", "", "", "", "Example Industries Limited wins a large order", ET_LINK,
                         "2027-01-05T10:00:00+05:30")]}
    monkeypatch.setattr(news_feeds, "read", lambda source, fetch=None: feeds[source] if not isinstance(
        feeds[source], Exception) else (_ for _ in ()).throw(feeds[source]))
    monkeypatch.setattr(news_store, "load", lambda: news_store._empty())
    monkeypatch.setattr(news_store, "save", lambda state: None)
    alerts["now"] = datetime(2027, 1, 5, 10, 0, tzinfo=IST)
    run(env, lambda: env.j._news_tick())
    assert "Example" not in caplog.text


def test_unclear_filing_opens_the_question_after_it_is_told(env, alerts, gate):
    alerts["alerts"]["waiting"] = [dict(NEWS, unclear=True, filing="Filing text", asked=True, full_after="")]
    reply, answered_by, shown, ask_id = run(env, lambda: env.j._alert_answer("yes", False))
    assert news_escalate.ASK[0] in reply
    assert env.j.asks.current()["kind"] == "news_escalate"
    assert ask_id == env.j.asks.current()["id"]


def _open_escalation(env, alerts, gate, filing="Filing text"):
    alerts["alerts"]["waiting"] = [dict(NEWS, unclear=True, filing=filing, asked=True, full_after="")]
    run(env, lambda: env.j._alert_answer("yes", False))


def test_self_sends_nothing(env, alerts, gate, monkeypatch):
    sent = []
    monkeypatch.setattr(env.j.brain, "ask_once", lambda text: sent.append(text) or "x", raising=False)
    _open_escalation(env, alerts, gate)
    assert sent == []
    ask(env, "khud")
    assert sent == []
    assert env.j.asks.current() is None


def test_claude_gets_the_filing_and_only_after_the_answer(env, alerts, gate, monkeypatch):
    sent = []
    monkeypatch.setattr(env.j.brain, "ask_once", lambda text: sent.append(text) or "Dividend of Rs 2 was declared.", raising=False)
    _open_escalation(env, alerts, gate, filing="Filing text")
    assert sent == []                                  # nothing is sent before the answer
    ask(env, "Claude")
    assert sent == [news_escalate.prompt("Filing text")]
    assert any("Claude's highlights" in line for line in friday_lines(env))


def test_claude_failure_tries_no_other_service(env, alerts, gate, monkeypatch):
    sent = []
    monkeypatch.setattr(env.j.brain, "ask_once", lambda text: sent.append(text) or brain.SORRY, raising=False)
    _open_escalation(env, alerts, gate)
    ask(env, "Claude")
    assert len(sent) == 1
    assert "Claude is unavailable." in friday_lines(env)[-1]


def test_short_answer_opens_no_question(env, alerts, gate):
    alerts["alerts"]["waiting"] = [dict(NEWS, unclear=True, filing="Filing text", asked=True, full_after="")]
    run(env, lambda: env.j._alert_answer("short", False))
    assert env.j.asks.current() is None


def test_follow_up_is_not_answered_as_a_portfolio_question(env, alerts, gate, monkeypatch):
    portfolio_calls, sent = [], []
    monkeypatch.setattr(env.j, "_portfolio_turn", lambda text: portfolio_calls.append(text), raising=False)
    monkeypatch.setattr(env.j.brain, "ask_once", lambda text: sent.append(text) or "It said a dividend.", raising=False)
    monkeypatch.setattr(portfolio_store, "known", lambda: [Instrument("INE000000001", "NSE:EXAMPLE",
                                                                       "Example Industries Limited")])
    env.j.news_session = news_escalate.Session(service="claude", filing="Filing text", turns=[],
                                               last=__import__("time").monotonic())
    ask(env, "ask Claude what Example Industries Limited said")
    assert portfolio_calls == []
    assert len(sent) == 1 and "Filing text" in sent[0]


def test_follow_up_about_my_target_stays_here(env, alerts, gate, monkeypatch):
    sent = []
    monkeypatch.setattr(env.j.brain, "ask_once", lambda text: sent.append(text) or "x", raising=False)
    env.j.news_session = news_escalate.Session(service="claude", filing="Filing text", turns=[],
                                               last=__import__("time").monotonic())
    ask(env, "ask Claude what is my target for this")
    assert sent == []
    assert news_escalate.STAYS_HERE in friday_lines(env)[-1]


class _FakeChatGPT:
    """Stands in for chatgpt.ChatGPT: records each call, answers with the text the test gives, and whether it stopped."""
    answer = "Dividend of Rs 2 declared."
    stopped = []

    def __init__(self, system_prompt=""):
        self.system_prompt = system_prompt

    def ask(self, text, context="", on_sentence=None, cancel=None):
        return type(self).answer

    def end_conversation(self):
        pass

    def stop(self):
        type(self).stopped.append(True)


@pytest.fixture
def fake_chatgpt(monkeypatch):
    import chatgpt
    _FakeChatGPT.stopped = []
    _FakeChatGPT.answer = "Dividend of Rs 2 declared."
    monkeypatch.setattr(chatgpt, "ChatGPT", _FakeChatGPT)
    return _FakeChatGPT


def test_chatgpt_success_is_returned_and_the_client_is_stopped(env, fake_chatgpt):
    assert env.j._ask_news_service("chatgpt", "prompt") == "Dividend of Rs 2 declared."
    assert fake_chatgpt.stopped == [True]


def test_chatgpt_sorry_is_a_failure_and_the_client_is_stopped(env, fake_chatgpt):
    import chatgpt
    fake_chatgpt.answer = chatgpt.SORRY
    assert env.j._ask_news_service("chatgpt", "prompt") is None
    assert fake_chatgpt.stopped == [True]


def test_chatgpt_flow_says_unavailable_on_failure(env, alerts, gate, fake_chatgpt):
    import chatgpt
    fake_chatgpt.answer = chatgpt.NOT_SIGNED_IN
    alerts["alerts"]["waiting"] = [dict(NEWS, unclear=True, filing="Filing text", asked=True, full_after="")]
    run(env, lambda: env.j._alert_answer("yes", False))
    ask(env, "chatgpt")
    assert "ChatGPT is unavailable." in friday_lines(env)[-1]
    assert fake_chatgpt.stopped
