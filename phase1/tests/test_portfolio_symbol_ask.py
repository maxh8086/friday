"""A lone symbol is asked about first: when the only portfolio signal in a sentence is a word that equals a confirmed
company's symbol, Friday asks "By '<word>', do you mean the company?" before answering it as a portfolio question. Yes
runs the normal portfolio turn; no handles the sentence as ordinary talk and does not ask about that word again. The
question keeps the sentence on this computer. The model and the quote sheet are faked: nothing leaves the machine."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import portfolio_chat  # noqa: E402
import server          # noqa: E402
from instruments import Instrument  # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402
from test_google_server import ask, friday_lines   # noqa: F401,E402
from test_portfolio_server import portfolio        # noqa: F401,E402

BEL = Instrument("INE000000001", "NSE:BEL", "Bharat Electronics Limited")


@pytest.fixture
def lone(env, portfolio, monkeypatch):
    """The portfolio turn is recorded; the ordinary answer is a fixed line. Nothing is read."""
    portfolio["known"] = [BEL]
    state = {"runs": []}

    def fake_run(text, level, model, hinglish, unlocked):
        state["runs"].append((text, level))
        return portfolio_chat.Result(reply="BEL is at 2,850.40.", table="", confirm=None, choices=[])

    monkeypatch.setattr(portfolio_chat, "run", fake_run)
    monkeypatch.setattr(server.Friday, "_ask_local", lambda self, text: (type("T", (), {
        "reply": "Ordinary answer.", "pending": None, "searches": 0, "sources": None})(), None))
    state["env"] = env
    return state


def test_pure_lone_symbol_is_found_as_said():
    word, item = portfolio_chat.lone_symbol("BEL", [BEL], False)
    assert word == "BEL" and item.symbol == "NSE:BEL"


@pytest.mark.parametrize("sentence", [
    "BEL ka haal",          # a price word
    "BEL shares",           # a price word
    "my BEL portfolio",     # a portfolio word
    "BEL ka sell target 450",  # a change request
    "Bharat Electronics",   # a company-name word
    "BEL nifty",            # an index word
])
def test_a_symbol_with_other_signal_is_not_lone(sentence):
    assert portfolio_chat.lone_symbol(sentence, [BEL], False) is None


def test_recent_portfolio_turn_is_never_lone():
    assert portfolio_chat.lone_symbol("BEL", [BEL], True) is None


def test_lone_symbol_asks_before_any_answer(lone):
    ask(lone["env"], "BEL")
    assert friday_lines(lone["env"])[-1] == "By 'BEL', do you mean the company?"
    assert lone["runs"] == []
    assert lone["env"].j.asks.current()["kind"] == "symbol_confirm"


def test_the_question_names_only_the_word_as_said(lone):
    ask(lone["env"], "bel")
    assert friday_lines(lone["env"])[-1] == "By 'bel', do you mean the company?"


def test_yes_runs_the_normal_portfolio_turn(lone):
    ask(lone["env"], "BEL")
    ask(lone["env"], "yes")
    assert lone["runs"] == [("BEL", "strong")]
    assert friday_lines(lone["env"])[-1] == "BEL is at 2,850.40."


def test_no_handles_the_sentence_as_ordinary_talk(lone):
    ask(lone["env"], "BEL")
    ask(lone["env"], "no")
    assert lone["runs"] == []
    assert friday_lines(lone["env"])[-1] == "Ordinary answer."


def test_no_is_not_asked_again_until_restart(lone):
    ask(lone["env"], "BEL")
    ask(lone["env"], "no")
    ask(lone["env"], "BEL")
    assert lone["env"].j.asks.current() is None
    assert lone["runs"] == []
    assert friday_lines(lone["env"])[-1] == "Ordinary answer."


def test_a_symbol_with_a_price_word_is_answered_as_before(lone):
    ask(lone["env"], "BEL ka haal")
    assert lone["env"].j.asks.current() is None
    assert lone["runs"] == [("BEL ka haal", "strong")]


def test_the_sentence_stays_on_this_computer_while_the_question_is_open(lone, portfolio):
    ask(lone["env"], "BEL")
    assert portfolio["calls"] == {"claude": [], "local": [], "chatgpt": []}
    assert lone["env"].j.asks.current()["kind"] == "symbol_confirm"
