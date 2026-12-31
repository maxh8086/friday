"""Portfolio questions in the server (v0.2.64): a strong match never reaches Claude, ChatGPT or a web search; a local
model failure is said, not handed to another engine; a portfolio turn is private and not logged; "ask Claude" cannot
send one; the confirm question saves only on yes. The quote sheet, the store and the model are faked:
nothing here reaches the network, Google or llama-server."""

import asyncio
import json
from datetime import datetime, timedelta, timezone
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import server          # noqa: E402
import chatgpt         # noqa: E402
import conversations   # noqa: E402
import google_auth     # noqa: E402
import hindi           # noqa: E402
import local_chat      # noqa: E402
import portfolio_store  # noqa: E402
import portfolio_backup  # noqa: E402
import private_items   # noqa: E402
import portfolio_chat  # noqa: E402
import portfolio_alerts  # noqa: E402
import price_source    # noqa: E402
import quotes          # noqa: E402
import settings        # noqa: E402
from quotes import Quote  # noqa: E402
from instruments import Instrument  # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402
from test_google_server import ask, friday_lines   # noqa: F401,E402

BEL = Instrument("INE000000001", "NSE:BEL", "Bharat Electronics Limited")
BEL_QUOTE = Quote("NSE:BEL", 2850.4, 1.2, "Bharat Electronics Ltd", None, "fresh")


@pytest.fixture
def portfolio(env, monkeypatch):
    """Personal computer, unlocked, Local engine with a model that calls stock_status then answers. Companies are kept in state; no engine other than the Local one is wanted unless a test says so."""
    from datetime import datetime, timedelta, timezone
    state = {"known": [], "saved": [], "calls": {"claude": [], "local": [], "chatgpt": []}}
    state["quote_time"] = datetime(2026, 12, 30, 11, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    monkeypatch.setattr(settings, "is_personal", lambda: True)
    monkeypatch.setattr(settings, "engine", lambda: "local")
    monkeypatch.setattr(settings, "local_model", lambda: "m")
    monkeypatch.setattr(settings, "stream_replies", lambda: False)
    monkeypatch.setattr(private_items.GATE, "unlocked", lambda: True)
    monkeypatch.setattr(portfolio_store, "known", lambda: list(state["known"]))
    monkeypatch.setattr(portfolio_store, "sheet_id", lambda: "sheet-test")

    def confirm(item):
        state["saved"].append(item)
        state["known"].append(item)

    monkeypatch.setattr(portfolio_store, "confirm", confirm)
    state.update(remote=None, remote_error=False, backup_calls=0, backup_status=("saved", portfolio_backup.SAVED_TEXT),
                 restore_calls=0)

    def remote_file():                       # the Drive backup file: none unless a test puts one there
        if state["remote_error"]:
            raise google_auth.GoogleError("Drive is unreachable.")
        return state["remote"]

    def backup_now():
        state["backup_calls"] += 1
        return state["backup_status"]

    def restore_now():
        state["restore_calls"] += 1
        return 2

    monkeypatch.setattr(portfolio_backup, "remote", remote_file)
    monkeypatch.setattr(portfolio_backup, "backup", backup_now)
    monkeypatch.setattr(portfolio_backup, "restore", restore_now)

    def get(symbols, sheet_id, now=None):
        quote = Quote(BEL_QUOTE.symbol, BEL_QUOTE.price, BEL_QUOTE.change_pct, BEL_QUOTE.name,
                      state["quote_time"], "fresh")
        return {symbol: quote for symbol in symbols if symbol == "NSE:BEL"}

    monkeypatch.setattr(quotes, "get", get)
    monkeypatch.setattr(local_chat, "supports_tools", lambda model: True)

    def model(path, body=None, timeout=10):
        if body and body["messages"][-1]["role"] == "tool":
            message = {"content": "BEL is at 2,850.40."}
        else:
            message = {"content": "", "tool_calls": [{"id": "c1", "function": {
                "name": "stock_status", "arguments": {"name": "BEL"}}}]}
        return {"choices": [{"message": message}], "usage": {}}

    monkeypatch.setattr(local_chat, "request", model)

    def recorder(name, result):
        def fake(*args, **kwargs):
            state["calls"][name].append(args)
            return result
        return fake

    monkeypatch.setattr(server.Friday, "_ask_claude", recorder("claude", ("Claude's answer.", None, 0)))
    monkeypatch.setattr(server.Friday, "_ask_local", recorder("local", (None, "Local failed.")))
    monkeypatch.setattr(chatgpt.ChatGPT, "ask", recorder("chatgpt", "ChatGPT's answer."))
    return state


def test_strong_match_never_reaches_claude(env, portfolio, monkeypatch):
    portfolio["known"] = [BEL]
    monkeypatch.setattr(settings, "engine", lambda: "claude")
    ask(env, "BEL ka haal")
    assert "2,850.40" in friday_lines(env)[-1]
    assert portfolio["calls"] == {"claude": [], "local": [], "chatgpt": []}


def test_local_failure_does_not_fall_back(env, portfolio, monkeypatch):
    portfolio["known"] = [BEL]
    monkeypatch.setattr(settings, "engine", lambda: "claude")

    def broken(*args, **kwargs):
        raise local_chat.LocalError("Local model stopped.")

    monkeypatch.setattr(portfolio_chat, "run", broken)
    ask(env, "BEL ka haal")
    assert friday_lines(env)[-1] == "Local model stopped."
    assert portfolio["calls"] == {"claude": [], "local": [], "chatgpt": []}


def test_turn_is_private_and_not_logged(env, portfolio, monkeypatch):
    portfolio["known"] = [BEL]
    stored, logged = [], []
    monkeypatch.setattr(conversations, "append", lambda turn, **kwargs: stored.append(turn))
    monkeypatch.setattr(server.Friday, "log", lambda self, *a, **k: logged.append(a))
    ask(env, "BEL ka haal")
    assert [turn["role"] for turn in stored] == ["user", "assistant"]
    assert all(turn.get("private") is True for turn in stored)
    assert logged == []


def test_ask_claude_about_portfolio_is_refused(env, portfolio, monkeypatch):
    portfolio["known"] = [BEL]
    monkeypatch.setattr(settings, "engine", lambda: "claude")
    ask(env, "ask Claude about my portfolio")
    assert env.j.asks.current() is None
    assert not any(m.get("type") == "web_question" for m in env.sent)
    assert "Send this to Claude" not in friday_lines(env)[-1]
    assert portfolio["calls"]["claude"] == []


def test_yes_saves_and_answers_the_stored_text(env, portfolio):
    ask(env, "portfolio BEL")
    assert "Do you mean Bharat Electronics Ltd (BEL)" in friday_lines(env)[-1]
    assert portfolio["saved"] == []
    ask(env, "yes")
    assert [item.symbol for item in portfolio["saved"]] == ["NSE:BEL"]
    assert "2,850.40" in friday_lines(env)[-1]


def test_no_drops_the_question_and_saves_nothing(env, portfolio):
    ask(env, "portfolio BEL")
    ask(env, "no")
    assert portfolio["saved"] == [] and env.j.asks.current() is None


def test_another_request_drops_the_question_and_saves_nothing(env, portfolio):
    ask(env, "portfolio BEL")
    ask(env, "what time is it")
    assert portfolio["saved"] == [] and env.j.asks.current() is None


def test_weak_without_tool_goes_to_engine(env, portfolio, monkeypatch):
    # local first (the user's decision): with Claude selected, the local model answers and Claude is not called
    monkeypatch.setattr(settings, "engine", lambda: "claude")
    monkeypatch.setattr(portfolio_chat, "run", lambda *args, **kwargs: None)
    import local_chat as lc
    monkeypatch.setattr(server.Friday, "_ask_local", lambda self, text, **kwargs: (lc.Turn(reply="Local answer."), None))
    ask(env, "BEL ka haal")
    assert portfolio["calls"]["claude"] == []
    assert friday_lines(env)[-1] == "Local answer."


def test_a_store_error_while_routing_is_treated_as_no_companies(env, portfolio, monkeypatch):

    def broken():
        raise portfolio_store.StoreError("Friday couldn't read its portfolio file, so it was left as it is.")

    monkeypatch.setattr(portfolio_store, "known", broken)
    ask(env, "mera portfolio")                        # routing reads no companies; the turn is said plainly
    assert "Friday couldn't read its portfolio file" in friday_lines(env)[-1]
    assert portfolio["saved"] == []


def test_a_mail_request_never_reaches_portfolio(env, portfolio, monkeypatch):
    portfolio["known"] = [BEL]
    calls = []
    monkeypatch.setattr(portfolio_chat, "run", lambda *args, **kwargs: calls.append(args))
    ask(env, "BEL mail")
    assert calls == []


# ----- v0.2.74: ask to unlock, the Hello check after yes, Sensex ------------

@pytest.fixture
def locked(portfolio, monkeypatch):
    """The gate starts closed; GATE.unlock is faked (no Windows Hello). Returns the list of unlock calls."""
    state = {"open": False, "calls": [], "result": "verified"}
    monkeypatch.setattr(private_items.GATE, "unlocked", lambda: state["open"])

    def fake_unlock(prompt):
        state["calls"].append(prompt)
        if state["result"] == "verified":
            state["open"] = True
        return state["result"]

    monkeypatch.setattr(private_items.GATE, "unlock", fake_unlock)
    return state


def test_locked_question_asks_and_reads_nothing(env, portfolio, locked):
    portfolio["known"] = [BEL]
    ask(env, "BEL ka haal")
    assert friday_lines(env)[-1] == hindi.plain_stops(portfolio_chat.UNLOCK_ASK[1])     # say_line's own tidy-up
    assert env.j.asks.current()["kind"] == "unlock_confirm"
    line = [m for m in env.sent if m.get("type") == "transcript" and m.get("who") == "friday"][-1]
    assert line.get("ask_id") == env.j.asks.current()["id"]                 # the Yes and No buttons on the line
    assert locked["calls"] == []
    assert not any("2,850" in line for line in friday_lines(env))


def test_yes_runs_the_check_then_answers(env, portfolio, locked, monkeypatch):
    portfolio["known"] = [BEL]
    logged = []
    monkeypatch.setattr(server.Friday, "log", lambda self, *a, **k: logged.append(a))
    ask(env, "what is the BEL price")
    assert locked["calls"] == []
    ask(env, "yes")
    assert len(locked["calls"]) == 1
    assert "2,850.40" in friday_lines(env)[-1]
    assert logged == []


def test_hindi_yes_runs_the_check(env, portfolio, locked):
    portfolio["known"] = [BEL]
    ask(env, "BEL ka haal")
    ask(env, "हाँ खोलो")
    assert len(locked["calls"]) == 1 and "2,850.40" in friday_lines(env)[-1]


def test_no_stays_locked(env, portfolio, locked):
    portfolio["known"] = [BEL]
    ask(env, "BEL ka haal")
    ask(env, "no")
    assert locked["calls"] == [] and env.j.asks.current() is None
    assert not any("2,850" in line for line in friday_lines(env))


def test_cancelled_check_says_so_and_reads_nothing(env, portfolio, locked):
    portfolio["known"] = [BEL]
    locked["result"] = "cancelled"
    ask(env, "what is the BEL price")
    ask(env, "yes")
    assert friday_lines(env)[-1] == "Private items stay locked."
    assert not any("2,850" in line for line in friday_lines(env))


def test_unlock_then_unconfirmed_company_opens_the_confirm_question(env, portfolio, locked):
    ask(env, "mera portfolio, BEL ka haal")
    ask(env, "yes")
    assert env.j.asks.current()["kind"] == "portfolio_confirm"
    assert "क्या आपका मतलब Bharat Electronics Ltd (BEL)" in friday_lines(env)[-1]


def test_near_miss_of_sensex_asks_first_and_reads_nothing(env, portfolio, monkeypatch):
    calls = []
    monkeypatch.setattr(quotes, "get", lambda symbols, sheet_id, now=None: calls.append(list(symbols)) or {})
    ask(env, "can six price")
    assert friday_lines(env)[-1] == portfolio_chat.SENSEX_ASK[0]
    assert env.j.asks.current()["kind"] == "sensex_confirm"
    assert calls == []


def test_sensex_yes_reads_the_sensex_line_only(env, portfolio, monkeypatch):
    from datetime import datetime, timedelta, timezone
    moment = datetime(2026, 12, 30, 11, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    calls = []

    def get(symbols, sheet_id, now=None):
        calls.append(list(symbols))
        return {quotes.SENSEX: Quote(quotes.SENSEX, 74000.5, 0.3, "SENSEX", moment, "fresh")}

    monkeypatch.setattr(quotes, "get", get)
    ask(env, "can six price")
    ask(env, "yes")
    assert calls and all(symbols == [quotes.SENSEX] for symbols in calls)
    assert "74,000.50" in friday_lines(env)[-1] and "2,850" not in friday_lines(env)[-1]


def test_recent_locked_sensex_price_is_answered_not_asked(env, portfolio, locked, monkeypatch):
    from datetime import datetime, timedelta, timezone
    import time
    moment = datetime(2026, 12, 30, 11, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    monkeypatch.setattr(quotes, "get", lambda symbols, sheet_id, now=None: {
        quotes.SENSEX: Quote(quotes.SENSEX, 74000.5, 0.3, "SENSEX", moment, "fresh"),
        quotes.NIFTY: Quote(quotes.NIFTY, 22500.1, 0.4, "NIFTY 50", moment, "fresh")})
    seen = []

    def model(path, body=None, timeout=10):
        if body and body["messages"][-1]["role"] == "tool":
            message = {"content": "SENSEX is at 74,000.50."}
        else:
            seen.append([t["function"]["name"] for t in body["tools"]])
            message = {"content": "", "tool_calls": [{"id": "c1", "function": {
                "name": "market_status", "arguments": {}}}]}
        return {"choices": [{"message": message}], "usage": {}}

    monkeypatch.setattr(local_chat, "request", model)
    env.j.last_portfolio_at = time.monotonic()
    ask(env, "Sensex ka price")
    assert env.j.asks.current() is None and locked["calls"] == []
    assert "74,000.50" in friday_lines(env)[-1]
    assert seen and "stock_status" not in seen[0]


def test_portfolio_origin_unlock_question_runs_the_check_on_yes(env, portfolio, locked, monkeypatch):
    portfolio["known"] = [BEL]
    monkeypatch.setattr(portfolio_chat, "run", lambda text, level, model, hinglish, unlocked:
                        portfolio_chat.Result(reply=portfolio_chat.UNLOCK_ASK[0], table="", confirm=None,
                                              ask="unlock") if not unlocked else portfolio_chat.Result(
                            reply="BEL is at 2,850.40.", table="", confirm=None))
    ask(env, "what is the BEL price")
    assert env.j.asks.current()["kind"] == "unlock_confirm" and locked["calls"] == []
    ask(env, "yes")
    assert len(locked["calls"]) == 1 and friday_lines(env)[-1] == "BEL is at 2,850.40."


# ----- v0.2.74: the local model may call unlock_private_items (general chat) -----

@pytest.fixture
def chat_ask(env, portfolio, monkeypatch):
    """The general Local path with the model replaced: a list of Turn results, one per call of _ask_local.
    Intent picking is off, so no model is asked anything else."""
    import intent
    monkeypatch.setattr(intent, "pick", lambda text: ("skipped", {}))
    script = []
    calls = []

    def fake(self, text, pending=None, approved=False, on_sentence=None, cancel=None, local_first=False):
        calls.append(text)
        return script.pop(0), None

    monkeypatch.setattr(server.Friday, "_ask_local", fake)
    return {"script": script, "calls": calls}


def test_general_user_asked_unlock_runs_the_check_directly(env, portfolio, locked, chat_ask):
    import local_chat as lc
    chat_ask["script"].append(lc.Turn(reply=None, unlock="user_asked"))
    ask(env, "tell me my bank details")
    assert len(locked["calls"]) == 1
    assert friday_lines(env)[-1] == "Private items are unlocked for 5 minutes."
    assert env.j.asks.current() is None


def test_general_needed_unlock_asks_first_then_answers_on_yes(env, portfolio, locked, chat_ask):
    import local_chat as lc
    chat_ask["script"] += [lc.Turn(reply=None, unlock="needed_to_answer"), lc.Turn(reply="Your bank note is here.")]
    ask(env, "tell me my bank details")
    assert friday_lines(env)[-1] == portfolio_chat.UNLOCK_ASK[0]
    assert locked["calls"] == [] and env.j.asks.current()["kind"] == "unlock_confirm"
    ask(env, "yes")
    assert len(locked["calls"]) == 1
    assert friday_lines(env)[-1] == "Your bank note is here."
    assert len(chat_ask["calls"]) == 2
    # the local turn stores its own answer (local_chat._finish): the server must not store a second copy
    import conversations
    stored = [turn["text"] for turn in conversations.current()["turns"] if turn["role"] == "assistant"]
    assert "Your bank note is here." not in stored


def test_general_needed_unlock_no_stays_locked(env, portfolio, locked, chat_ask):
    import local_chat as lc
    chat_ask["script"].append(lc.Turn(reply=None, unlock="needed_to_answer"))
    ask(env, "tell me my bank details")
    ask(env, "no")
    assert locked["calls"] == [] and friday_lines(env)[-1] == "Private items stay locked."
    assert len(chat_ask["calls"]) == 1


def test_general_unlock_cancelled_check_gives_no_answer(env, portfolio, locked, chat_ask):
    import local_chat as lc
    locked["result"] = "cancelled"
    chat_ask["script"].append(lc.Turn(reply=None, unlock="needed_to_answer"))
    ask(env, "tell me my bank details")
    ask(env, "yes")
    assert friday_lines(env)[-1] == "Private items stay locked." and len(chat_ask["calls"]) == 1


def test_claude_and_chatgpt_are_never_given_the_unlock_tool():
    from pathlib import Path
    root = Path(__file__).parent.parent
    for name in ["brain.py", "chatgpt.py", "askclaude.py"]:
        path = root / name
        if path.exists():
            assert "unlock_private_items" not in path.read_text(encoding="utf-8"), name


# ----- Task 8: changes saved only on yes, the pending account, backup and restore ----------------

def change_model(monkeypatch, name, arguments):
    """The local model calls one change tool, then says nothing: what is read back is the code's words."""
    def model(path, body=None, timeout=10):
        if body and body["messages"][-1]["role"] == "tool":
            message = {"content": "Proposed."}
        else:
            message = {"content": "", "tool_calls": [{"id": "c1", "function": {"name": name, "arguments": arguments}}]}
        return {"choices": [{"message": message}], "usage": {}}

    monkeypatch.setattr(local_chat, "request", model)


def held():
    return [(h.account, h.symbol, str(h.quantity)) for h in portfolio_store.holdings()]


def holding_change(env, portfolio, monkeypatch, text="I have 50 BEL shares in account 1234"):
    portfolio["known"] = [BEL]
    change_model(monkeypatch, "set_holding", {"name": "BEL", "quantity": 50, "account": "1234"})
    ask(env, text)


def test_yes_saves_the_change_and_backs_up_once(env, portfolio, monkeypatch):
    stored, logged = [], []
    monkeypatch.setattr(conversations, "append", lambda turn, **kwargs: stored.append(turn))
    monkeypatch.setattr(server.Friday, "log", lambda self, *a, **k: logged.append(a))
    holding_change(env, portfolio, monkeypatch)
    assert friday_lines(env)[-1].endswith(("Save?", "Save करूँ?"))
    assert env.j.asks.current()["kind"] == "portfolio_change"
    assert held() == [] and portfolio["backup_calls"] == 0
    ask(env, "yes")
    assert held() == [("1234", "NSE:BEL", "50")]
    assert portfolio["backup_calls"] == 1
    assert friday_lines(env)[-1].startswith("Saved on this PC.")
    assert stored and all(turn.get("private") is True for turn in stored)
    assert logged == []


@pytest.mark.parametrize("words", ["save", "save karo", "सेव करो", "yes"])
def test_each_yes_word_saves(env, portfolio, monkeypatch, words):
    holding_change(env, portfolio, monkeypatch)
    ask(env, words)
    assert held() == [("1234", "NSE:BEL", "50")]


def test_no_saves_nothing(env, portfolio, monkeypatch):
    holding_change(env, portfolio, monkeypatch)
    ask(env, "no")
    assert held() == [] and portfolio["backup_calls"] == 0 and env.j.asks.current() is None


def test_another_request_drops_the_change_and_saves_nothing(env, portfolio, monkeypatch):
    holding_change(env, portfolio, monkeypatch)
    ask(env, "what time is it")
    assert held() == [] and portfolio["backup_calls"] == 0 and env.j.asks.current() is None


def test_a_yes_after_thirty_seconds_saves_nothing(env, portfolio, monkeypatch):
    holding_change(env, portfolio, monkeypatch)
    env.j.asks.expire(env.j.asks.current()["id"])          # the 30 seconds ran out
    ask(env, "yes")
    assert held() == [] and portfolio["backup_calls"] == 0


def test_a_change_is_not_saved_when_the_items_locked_meanwhile(env, portfolio, monkeypatch):
    holding_change(env, portfolio, monkeypatch)
    monkeypatch.setattr(private_items.GATE, "unlocked", lambda: False)
    ask(env, "yes")
    assert held() == [] and portfolio["backup_calls"] == 0
    assert friday_lines(env)[-1] == server.LOCKED_NOT_SAVED[0]


def test_a_failed_backup_adds_one_line(env, portfolio, monkeypatch):
    portfolio["backup_status"] = ("failed", "Drive is unreachable.")
    holding_change(env, portfolio, monkeypatch)
    ask(env, "yes")
    assert held() == [("1234", "NSE:BEL", "50")]
    assert friday_lines(env)[-1].startswith("Saved on this PC.") and "Drive is unreachable." in friday_lines(env)[-1]


def test_a_newer_backup_is_named_and_not_overwritten(env, portfolio, monkeypatch):
    portfolio["backup_status"] = ("newer", portfolio_backup.NEWER_TEXT)
    holding_change(env, portfolio, monkeypatch)
    ask(env, "yes")
    assert held() == [("1234", "NSE:BEL", "50")]
    assert portfolio_backup.NEWER_TEXT in friday_lines(env)[-1]


def test_a_bare_account_answer_opens_the_readback(env, portfolio, monkeypatch):
    portfolio["known"] = [BEL]
    change_model(monkeypatch, "set_holding", {"name": "BEL", "quantity": 50})
    ask(env, "I have 50 BEL shares")
    assert friday_lines(env)[-1] == portfolio_chat.ACCOUNT_ASK[0]
    assert env.j.portfolio_pending is not None and env.j.asks.current() is None
    ask(env, "1234")
    assert friday_lines(env)[-1].endswith(("Save?", "Save करूँ?")) and "1234" in friday_lines(env)[-1]
    assert env.j.asks.current()["kind"] == "portfolio_change" and env.j.portfolio_pending is None
    ask(env, "yes")
    assert held() == [("1234", "NSE:BEL", "50")]


@pytest.mark.parametrize("answer", ["१२३४", "Zerodha"])
def test_the_account_answer_takes_devanagari_digits_or_a_stored_broker(env, portfolio, monkeypatch, answer):
    portfolio["known"] = [BEL]
    portfolio_store.set_holding(BEL, "1234", 10, "Zerodha")
    portfolio_store.set_holding(BEL, "5678", 10, "HDFC Securities")   # two accounts: the answer is asked
    change_model(monkeypatch, "set_holding", {"name": "BEL", "quantity": 50})
    ask(env, "I have 50 BEL shares")
    ask(env, answer)
    assert env.j.asks.current()["kind"] == "portfolio_change"
    ask(env, "yes")
    assert ("1234", "NSE:BEL", "50") in held()


def test_a_pending_account_answer_older_than_sixty_seconds_saves_nothing(env, portfolio, monkeypatch):
    import time
    portfolio["known"] = [BEL]
    change_model(monkeypatch, "set_holding", {"name": "BEL", "quantity": 50})
    ask(env, "I have 50 BEL shares")
    changes, hindi, _ = env.j.portfolio_pending
    env.j.portfolio_pending = (changes, hindi, time.monotonic() - 61)
    ask(env, "1234")
    assert held() == [] and env.j.portfolio_pending is None and env.j.asks.current() is None


def test_a_change_request_wins_over_memory(env, portfolio, monkeypatch):
    remembered = []
    monkeypatch.setattr(env.j.memory_book, "handle", lambda text: remembered.append(text) or "Remembered.")
    holding_change(env, portfolio, monkeypatch, text="remember that I have 50 BEL shares in account 1234")
    assert remembered == []
    assert env.j.asks.current()["kind"] == "portfolio_change"


@pytest.mark.parametrize("text, tool, arguments", [
    ("account 1234 mere paas 50 BEL hai", "set_holding", {"name": "BEL", "quantity": 50, "account": "1234"}),
    ("BEL ka sell target 450 rakho", "set_levels", {"name": "BEL", "sell": 450}),
    ("remember that I have 50 BEL shares in account 1234", "set_holding", {"name": "BEL", "quantity": 50, "account": "1234"}),
])
def test_change_phrases_never_reach_claude_or_chatgpt(env, portfolio, monkeypatch, text, tool, arguments):
    portfolio["known"] = [BEL]
    monkeypatch.setattr(settings, "engine", lambda: "claude")
    change_model(monkeypatch, tool, arguments)
    ask(env, text)
    assert friday_lines(env)[-1].endswith(("Save?", "Save करूँ?"))
    assert portfolio["calls"] == {"claude": [], "local": [], "chatgpt": []}


def test_ask_claude_cannot_send_a_change(env, portfolio, monkeypatch):
    portfolio["known"] = [BEL]
    monkeypatch.setattr(settings, "engine", lambda: "claude")
    change_model(monkeypatch, "set_holding", {"name": "BEL", "quantity": 50, "account": "1234"})
    ask(env, "ask Claude: account 1234 mere paas 50 BEL hai")
    assert portfolio["calls"]["claude"] == [] and portfolio["calls"]["chatgpt"] == []
    assert not any(m.get("type") == "web_question" for m in env.sent)


def test_restore_is_offered_first_and_runs_only_on_yes(env, portfolio, monkeypatch):
    portfolio["known"] = [BEL]
    portfolio["remote"] = {"id": "f1", "revision": 3}
    ask(env, "BEL ka haal")
    assert env.j.asks.current()["kind"] == "portfolio_restore"
    assert portfolio["restore_calls"] == 0 and "2,850" not in friday_lines(env)[-1]
    ask(env, "no")
    assert portfolio["restore_calls"] == 0 and "2,850.40" in friday_lines(env)[-1]


def test_yes_to_restore_restores_then_answers(env, portfolio, monkeypatch):
    portfolio["known"] = [BEL]
    portfolio["remote"] = {"id": "f1", "revision": 3}
    ask(env, "BEL ka haal")
    ask(env, "yes")
    assert portfolio["restore_calls"] == 1
    assert "2,850.40" in friday_lines(env)[-1]


def test_drive_failing_while_looking_for_restore_just_answers(env, portfolio, monkeypatch):
    portfolio["known"] = [BEL]
    portfolio["remote_error"] = True
    ask(env, "BEL ka haal")
    assert env.j.asks.current() is None and portfolio["restore_calls"] == 0
    assert "2,850.40" in friday_lines(env)[-1]


def test_backup_command_backs_up_and_is_private(env, portfolio, monkeypatch):
    stored, logged = [], []
    monkeypatch.setattr(conversations, "append", lambda turn, **kwargs: stored.append(turn))
    monkeypatch.setattr(server.Friday, "log", lambda self, *a, **k: logged.append(a))
    ask(env, "backup portfolio")
    assert portfolio["backup_calls"] == 1
    assert friday_lines(env)[-1] == portfolio_backup.SAVED_TEXT
    assert stored and all(turn.get("private") is True for turn in stored) and logged == []


def test_restore_command_needs_a_yes(env, portfolio, monkeypatch):
    ask(env, "restore portfolio")
    assert env.j.asks.current()["kind"] == "portfolio_restore" and portfolio["restore_calls"] == 0
    ask(env, "yes")
    assert portfolio["restore_calls"] == 1


def test_a_price_level_is_a_change_not_a_reminder(env, portfolio, monkeypatch):
    portfolio["known"] = [BEL]
    change_model(monkeypatch, "watch", {"name": "BEL"})
    ask(env, "BEL 450 pe aaye to yaad dilana")
    assert env.j.asks.current()["kind"] == "portfolio_change"
    assert friday_lines(env)[-1].endswith(("Save?", "Save करूँ?"))


def test_a_timed_reminder_about_a_sell_target_stays_a_reminder(env, portfolio, monkeypatch):
    portfolio["known"] = [BEL]
    change_model(monkeypatch, "set_levels", {"name": "BEL", "sell": 450})
    ask(env, "remind me tomorrow at 5 pm to check my sell target")   # "tomorrow": never already past
    assert env.j.asks.current()["kind"] == "reminder"
    assert portfolio["calls"]["claude"] == []


def test_a_long_sentence_is_not_an_account_answer(env, portfolio, monkeypatch):
    portfolio["known"] = [BEL]
    change_model(monkeypatch, "set_holding", {"name": "BEL", "quantity": 50})
    ask(env, "I have 50 BEL shares")
    assert env.j.portfolio_pending is not None
    ask(env, "add 100 TCS to account 1234")
    assert held() == [] and env.j.portfolio_pending is None
    assert "Bharat" not in friday_lines(env)[-1]
    assert not friday_lines(env)[-1].endswith(("Save?", "Save करूँ?"))


def test_restore_command_offers_replace_when_a_local_file_exists(env, portfolio, monkeypatch):
    portfolio_store.set_holding(BEL, "1234", 1)
    ask(env, "restore portfolio")
    assert friday_lines(env)[-1] == server.REPLACE_ASK[0]
    assert env.j.asks.current()["kind"] == "portfolio_restore"


def test_restore_command_without_a_local_file_says_no_backup_here(env, portfolio, monkeypatch):
    ask(env, "restore portfolio")
    assert friday_lines(env)[-1] == server.RESTORE_ASK[0]


def test_no_securities_refresh_runs_at_start_up():
    assert not hasattr(server, "securities_loop") and not hasattr(server, "securities_pass")
    assert not hasattr(server, "SECURITIES_INTERVAL_SECONDS")


# --- price alerts (Task 5): the watcher asks first, answers come from the question, nothing is logged or sent to a model

ALERT_DAY = datetime(2026, 12, 31, 10, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))


@pytest.fixture
def watching(env, portfolio, monkeypatch):
    """A drop watch on BEL (reference 2850, 10 percent: level 2565) and a sell level of 2400, the alert state kept in
    memory, and a price feed the test sets: a quote at 2500 crosses both levels. No model, no sheet, no file."""
    state = {"price": 2500.0, "now": ALERT_DAY, "nifty": ALERT_DAY, "closed": False, "fail": False, "calls": 0,
             "alerts": {"fired": [], "waiting": [], "closed_on": "", "unavailable_on": ""}}
    monkeypatch.setattr(portfolio_store, "watches", lambda: {"NSE:BEL": portfolio_store.Watch(
        "NSE:BEL", 2850.0, "09:20", 10.0)})
    monkeypatch.setattr(portfolio_store, "levels", lambda: {"NSE:BEL": portfolio_store.Levels("NSE:BEL", None, 2400.0)})
    monkeypatch.setattr(portfolio_store, "alert_state", lambda: json.loads(json.dumps(state["alerts"])))
    monkeypatch.setattr(portfolio_store, "save_alert_state", lambda new: state.update(alerts=json.loads(json.dumps(new))))
    monkeypatch.setattr(portfolio_alerts, "now", lambda: state["now"])
    monkeypatch.setattr(settings, "is_personal", lambda: True)
    monkeypatch.setattr(settings, "listen_language", lambda: "en")     # the English question line (en+hi is tested below)
    spoken = []
    env.j.speak_reply = spoken.append                # the instance speaks into the list (the fixture stubs it too)

    def feed(items, sheet_id, now=None):
        state["calls"] += 1
        if state["fail"]:
            raise google_auth.GoogleError("Sheets is unreachable.")
        status = "closed" if state["closed"] else "fresh"
        return {"NSE:BEL": Quote("NSE:BEL", state["price"], None, "Bharat Electronics Ltd", state["now"], status),
                quotes.NIFTY: Quote(quotes.NIFTY, 24000.0, None, "Nifty 50", state["nifty"], status)}

    monkeypatch.setattr(price_source, "get", feed)
    state["spoken"] = spoken
    env.j.state = "idle"                  # Friday is free to speak, as after start-up
    settings.mark_price_broker_asked()    # the price choice question is tested in test_price_choice.py
    return state


def tick(env):
    run(env, lambda: env.j._alert_tick())


def alert_lines(env):
    return [line for line in friday_lines(env) if line == hindi.plain_stops(portfolio_alerts.ASK[0])]


def test_a_crossed_level_asks_first_and_says_nothing_about_the_company(env, portfolio, watching):
    tick(env)
    assert friday_lines(env) == [hindi.plain_stops(portfolio_alerts.ASK[0])]
    assert watching["spoken"] == [portfolio_alerts.ASK[0]]
    assert env.j.asks.current()["kind"] == "price_alert"
    assert watching["calls"] == 1 and portfolio["calls"] == {"claude": [], "local": [], "chatgpt": []}


def test_two_crossed_levels_share_one_question(env, portfolio, watching):
    tick(env)
    tick(env)
    assert len(alert_lines(env)) == 1
    assert len(watching["alerts"]["waiting"]) == 2


def test_yes_while_locked_asks_hello_first_then_gives_the_full_text_privately(env, portfolio, watching, locked,
                                                                               monkeypatch):
    stored, logged = [], []
    monkeypatch.setattr(conversations, "append", lambda turn, **kwargs: stored.append(turn))
    monkeypatch.setattr(server.Friday, "log", lambda self, *a, **k: logged.append(a))
    tick(env)
    ask(env, "yes")
    assert len(locked["calls"]) == 1
    assert "Bharat Electronics Ltd: price 2500.00 is at or below your drop level of 2565.00." in friday_lines(env)[-1]
    assert watching["alerts"]["waiting"] == []
    assert all(turn.get("private") is True for turn in stored) and stored
    assert logged == []


def test_a_no_keeps_the_alert_waiting_and_it_is_not_asked_again(env, portfolio, watching):
    tick(env)
    ask(env, "no")
    assert env.j.asks.current() is None
    tick(env)                                              # a later check: the same level, not asked again
    assert env.j.asks.current() is None and len(alert_lines(env)) == 1
    assert len(watching["alerts"]["waiting"]) == 2 and all(i["asked"] for i in watching["alerts"]["waiting"])


def test_price_alerts_tells_what_waits_after_a_hello_check(env, portfolio, watching, locked):
    tick(env)
    ask(env, "no")
    ask(env, "price alerts")
    assert len(locked["calls"]) == 1
    assert "2500.00" in friday_lines(env)[-1]
    assert watching["alerts"]["waiting"] == []


def test_short_names_the_company_and_gives_the_full_text_after_the_close(env, portfolio, watching):
    tick(env)
    ask(env, "short")
    assert "Bharat Electronics Ltd has reached one of your price levels." in friday_lines(env)[-1]
    assert "2500" not in friday_lines(env)[-1]
    assert env.j.asks.current() is None and watching["alerts"]["waiting"][0]["full_after"]
    watching["now"] = ALERT_DAY.replace(hour=15, minute=30)
    watching["nifty"] = watching["now"]
    tick(env)
    assert env.j.asks.current()["kind"] == "price_alert"
    ask(env, "yes")
    assert "2500.00" in friday_lines(env)[-1]


def test_silent_shows_the_full_text_and_does_not_speak_it(env, portfolio, watching):
    tick(env)
    watching["spoken"].clear()
    ask(env, "silent")
    assert "2500.00" in friday_lines(env)[-1]
    assert watching["spoken"] == []


def test_muted_shows_the_full_text_without_speaking(env, portfolio, watching):
    tick(env)
    watching["spoken"].clear()
    env.j.muted = True
    ask(env, "yes")
    assert "2500.00" in friday_lines(env)[-1]
    assert watching["spoken"] == []


def test_a_fired_level_does_not_repeat_after_a_restart(env, portfolio, watching):
    tick(env)
    ask(env, "no")
    env.j._alert_last = None                               # Friday restarts: the state is kept, the check starts again
    tick(env)
    assert env.j.asks.current() is None and len(watching["alerts"]["waiting"]) == 2


SATURDAY = datetime(2027, 1, 2, 11, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))


def test_the_first_check_after_start_reports_a_level_crossed_while_friday_was_off(env, portfolio, watching):
    watching.update(now=SATURDAY, nifty=SATURDAY, closed=True, price=2600.0)      # a Saturday; the sell level 2400 is crossed
    tick(env)
    assert len(watching["alerts"]["waiting"]) == 1
    assert watching["alerts"]["waiting"][0]["kind"] == "sell"
    tick(env)                                                                     # the second tick does nothing
    assert len(watching["alerts"]["waiting"]) == 1 and watching["calls"] == 1


def test_a_check_outside_market_hours_after_the_first_reads_nothing(env, portfolio, watching):
    watching.update(now=SATURDAY, nifty=SATURDAY, closed=True, price=2600.0)
    tick(env)
    env.j._alert_last = SATURDAY - timedelta(minutes=10)                          # a later tick, not the first
    watching["calls"] = 0
    tick(env)
    assert watching["calls"] == 0


def test_the_question_waits_while_friday_is_busy_and_is_asked_when_idle(env, portfolio, watching):
    env.j.busy = True
    tick(env)
    assert env.j.asks.current() is None
    assert [w.get("asked") for w in watching["alerts"]["waiting"]] == [False, False]
    env.j.busy = False
    tick(env)
    assert env.j.asks.current()["kind"] == "price_alert"
    assert all(w["asked"] for w in watching["alerts"]["waiting"])


def test_the_question_waits_during_a_pause(env, portfolio, watching):
    env.j.pause_hold = True
    tick(env)
    assert env.j.asks.current() is None
    assert [w.get("asked") for w in watching["alerts"]["waiting"]] == [False, False]
    env.j.pause_hold = False
    tick(env)
    assert env.j.asks.current()["kind"] == "price_alert"


def test_the_question_line_adds_the_hindi_question_only_for_en_plus_hi(monkeypatch):
    english = portfolio_alerts.ASK[0]
    assert portfolio_alerts.question_line("en") == english
    assert portfolio_alerts.question_line("en+hi") == english + " क्या मैं आपको बताऊँ?"


def test_guest_mode_watches_nothing(env, portfolio, watching, monkeypatch):
    monkeypatch.setattr(settings, "is_personal", lambda: False)
    tick(env)
    assert watching["calls"] == 0 and friday_lines(env) == []


def test_a_failed_read_in_market_hours_says_unavailable_once_a_day(env, portfolio, watching):
    watching["fail"] = True
    tick(env)
    watching["now"] = ALERT_DAY.replace(minute=6)
    env.j._alert_last = None
    tick(env)
    lines = [line for line in friday_lines(env) if line == portfolio_alerts.UNAVAILABLE[0]]
    assert len(lines) == 1 and watching["alerts"]["fired"] == []


def test_the_closing_line_is_asked_once_after_the_close(env, portfolio, watching, locked):
    watching["now"] = ALERT_DAY.replace(hour=16, minute=0)
    watching["nifty"] = ALERT_DAY.replace(hour=15, minute=29)
    watching["closed"] = True
    env.j._alert_last = ALERT_DAY.replace(hour=9, minute=0)   # a later tick: not the first check after start
    tick(env)
    ask(env, "yes")
    assert friday_lines(env)[-1] == "Bharat Electronics Ltd: closing price 2500.00."
    watching["now"] = ALERT_DAY.replace(hour=16, minute=5)
    tick(env)
    assert env.j.asks.current() is None
