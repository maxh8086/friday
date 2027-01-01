"""Which sentences reach the broker picker, and what it may answer. The model is faked."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import broker_ask   # noqa: E402
import intent       # noqa: E402
import llama        # noqa: E402
from broker_ask import Ask  # noqa: E402


@pytest.fixture
def model(monkeypatch):
    """A fake llama-server: state["call"] is the tool call's arguments (None: no call); state["bodies"] the requests."""
    state = {"call": None, "bodies": []}
    monkeypatch.setattr(intent, "model_ready", lambda: True)

    def fake_call(path, body=None, timeout=10):
        state["bodies"].append(body)
        calls = [] if state["call"] is None else [
            {"function": {"name": "read_broker", "arguments": json.dumps(state["call"])}}]
        return {"choices": [{"message": {"content": "", "tool_calls": calls}}]}

    monkeypatch.setattr(llama, "call", fake_call)
    return state


@pytest.mark.parametrize("text", [
    "upstox funds", "kitna paisa bacha hai", "show my positions", "आज के ऑर्डर बताओ", "मेरा बैलेंस",
    "which IPOs are open", "my SIP status", "did any GTT trigger", "zerodha profile", "margin kitna use hua",
    "mutual fund ka profit", "ज़ेरोधा में क्या है", "आईपीओ कौन से खुले हैं", "today's trades",
])
def test_account_words(text):
    assert broker_ask.has_account_word(text)


@pytest.mark.parametrize("text", ["what's the weather", "mute yourself", "tell me about BEL", "mere shares", ""])
def test_ordinary_sentences_are_not_asked(text):
    assert not broker_ask.has_account_word(text)


def test_the_tool_call_becomes_an_ask(model):
    model["call"] = {"topic": "funds", "broker": "upstox", "name": ""}
    assert broker_ask.pick("upstox funds") == Ask("funds", "upstox", "")
    body = model["bodies"][0]
    assert [m["content"] for m in body["messages"] if m["role"] == "user"] == ["upstox funds"]
    assert len(body["messages"]) == 2 and body["temperature"] == 0


def test_the_brokers_named_in_the_sentence_win_over_the_model(model):
    model["call"] = {"topic": "funds", "broker": "zerodha"}
    assert broker_ask.pick("upstox funds").broker == "upstox"
    model["call"] = {"topic": "funds", "broker": "zerodha"}
    assert broker_ask.pick("mera balance").broker == "any"    # no broker said: never guessed


@pytest.mark.parametrize("call", [None, {"topic": "delete_all", "broker": "any"}, {"broker": "any"}, {}])
def test_no_usable_call_is_none(model, call):
    model["call"] = call
    assert broker_ask.pick("my balance") is None


def test_alerts_count_only_when_zerodha_is_named(model):
    model["call"] = {"topic": "alerts", "broker": "any"}
    assert broker_ask.pick("my alerts") is None
    assert broker_ask.pick("zerodha alerts").topic == "alerts"


def test_ipo_name_is_cleaned(model):
    model["call"] = {"topic": "ipo", "broker": "any", "name": "  Acme\nLtd  "}
    assert broker_ask.pick("acme ipo allotment kab hai").name == "Acme Ltd"


def test_long_text_and_no_model_are_skipped(model, monkeypatch):
    assert broker_ask.pick("balance " * 100) == "skipped"
    monkeypatch.setattr(intent, "model_ready", lambda: False)
    assert broker_ask.pick("my balance") == "skipped"
    assert model["bodies"] == []


def test_a_server_error_is_skipped(model, monkeypatch):
    def broken(*args, **kwargs):
        raise OSError("down")
    monkeypatch.setattr(llama, "call", broken)
    assert broker_ask.pick("my balance") == "skipped"


@pytest.mark.parametrize("topic, broker, signed_in, want", [
    ("funds", "upstox", [], ["upstox"]),
    ("funds", "any", ["zerodha"], ["zerodha"]),
    ("funds", "any", ["upstox", "zerodha"], ["upstox", "zerodha"]),
    ("funds", "any", [], "say which"),
    ("ipos", "any", [], ["upstox"]),
    ("gtt", "any", ["upstox"], ["zerodha"]),
    ("ipos", "zerodha", ["zerodha"], "lacks"),
])
def test_which_brokers_are_read(topic, broker, signed_in, want):
    assert broker_ask.brokers_for(Ask(topic, broker, ""), signed_in) == want


@pytest.mark.parametrize("text", [
    "delete my zerodha GTT", "cancel my upstox order", "zerodha gtt delete karo", "order cancel kar do",
    "ज़ेरोधा GTT हटा दो", "please sell my positions",
])
def test_an_order_to_change_is_a_change_whatever_the_model_says(model, text):
    model["call"] = {"topic": "gtt", "broker": "any"}
    assert broker_ask.pick(text).topic == "change"


@pytest.mark.parametrize("text", ["was my order cancelled", "did the sell order go through", "मेरे सेल ऑर्डर का status"])
def test_a_question_about_a_change_stays_a_read(model, text):
    model["call"] = {"topic": "orders", "broker": "any"}
    assert broker_ask.pick(text).topic == "orders"


def test_mtf_needs_the_words_else_it_is_funds(model):
    model["call"] = {"topic": "mtf", "broker": "any"}
    assert broker_ask.pick("मेरा मार्जिन कितना है").topic == "funds"
    assert broker_ask.pick("my MTF positions").topic == "mtf"
    assert broker_ask.pick("margin funded positions").topic == "mtf"
