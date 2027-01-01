"""CDSL companies in the server (portfolio stage 3, tasks 3 and 4): nothing is read before a yes, one
company is asked at a time, "watchlist" sets the drop watch, "portfolio" uses the change flow, neither and
stop behave as the plan says, every line is private, the wrong symbol is never used, and the daily scan
and its notice are private. The mail scan, the quote sheet, the price read and the local model are
faked: nothing here reaches the network, Google or llama-server."""

import asyncio
import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import server          # noqa: E402
import cdsl_import     # noqa: E402
import conversations   # noqa: E402
import google_auth     # noqa: E402
import local_chat      # noqa: E402
import portfolio_store  # noqa: E402
import price_source    # noqa: E402
import private_items   # noqa: E402
import quotes          # noqa: E402
import settings        # noqa: E402
from cdsl_import import Scan  # noqa: E402
from quotes import Quote      # noqa: E402
from instruments import Instrument  # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402
from test_google_server import ask, friday_lines   # noqa: F401,E402
from test_portfolio_server import portfolio, locked, BEL, change_model   # noqa: F401,E402
from test_cdsl_import import gmail_api, markup_with, message, row, table   # noqa: E402

ISIN = "INE000000001"              # the same invented ISIN as BEL in test_portfolio_server
BEL_LABEL = "Bharat Electronics Limited (NSE:BEL)"
OTHER_ISIN = "INE000000002"
OTHER = Instrument(OTHER_ISIN, "NSE:INV", "Invented Tools Limited")
OTHER_LABEL = "Invented Tools Limited (NSE:INV)"

# the exact English wording of the plan (cdsl_import.py holds the same pairs)
ALLOW_EN = ("Friday will read only mails from CDSL with the subject 'Transactions In Your Demat Account' from the last "
            "year. Allow?")
NOT_ALLOWED_EN = "Okay. Nothing was read."
NO_MORE_EN = "No companies are waiting."
NOTICE_EN = "There are new companies from your demat mail."
STOPPED_EN = "Okay. Say 'import demat mails' to go on."

REAL_SCAN = cdsl_import.scan
REAL_SYMBOL_FOR = cdsl_import.symbol_for


@pytest.fixture
def cdsl(portfolio, tmp_path, monkeypatch):
    """The real store, in a temporary file; the mail scan, the symbol lookup and the price read are faked. The scan
    finds BEL unless a test sets state["scan"]; an Exception there is raised by the scan."""
    monkeypatch.setattr(portfolio_store, "FILE", tmp_path / "portfolio.bin")
    state = {"scans": 0, "scan": Scan(mail_ids=["m1"], companies=[(ISIN, BEL.name)], unreadable_dates=[]),
             "symbols": {BEL.name: BEL, OTHER.name: OTHER}, "price": "fresh", "quote_time": portfolio["quote_time"]}

    def fake_scan():
        state["scans"] += 1
        if isinstance(state["scan"], Exception):
            raise state["scan"]
        return state["scan"]

    def fake_symbol(name):
        return state["symbols"].get(name)

    def fake_price(items, sheet_id, now=None):
        if state["price"] == "error":
            raise google_auth.GoogleError("The quote sheet is unreachable.")
        if state["price"] == "none":
            return {}
        return {item.symbol: Quote(item.symbol, 2850.4, 1.2, item.name, state["quote_time"], "fresh") for item in items}

    monkeypatch.setattr(cdsl_import, "scan", fake_scan)
    monkeypatch.setattr(cdsl_import, "symbol_for", fake_symbol)
    monkeypatch.setattr(price_source, "get", fake_price)
    return state


def allow():
    portfolio_store.allow_cdsl()


def questions(state):
    """The private lines that ask watchlist or portfolio, each as its transcript message."""
    return [m for m in state.sent if m.get("type") == "transcript" and m.get("who") == "friday"
            and "watchlist or portfolio?" in m["text"]]


def waiting_isins():
    return [isin for isin, _name in portfolio_store.waiting_companies()]


# ----- command and answer words (whole sentences only) --------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "import demat mails", "import demat mail", "import my demat mails", "import cdsl mails",
    "demat mails import karo", "demat mail import karo", "डीमैट मेल इम्पोर्ट करो", "डीमैट मेल इंपोर्ट करो",
    "Friday, import demat mails please.",
])
def test_command_and_answer_words(text):
    assert cdsl_import.command(text) is True


def test_import_my_mails_is_not_the_command():
    assert cdsl_import.command("import my mails") is False
    assert cdsl_import.command("tell me about demat mails") is False


@pytest.mark.parametrize("text, word", [
    ("watchlist", "watchlist"), ("Watch List", "watchlist"), ("add to watchlist", "watchlist"),
    ("वॉचलिस्ट", "watchlist"), ("portfolio", "portfolio"), ("add to portfolio.", "portfolio"),
    ("पोर्टफोलियो", "portfolio"), ("neither", "neither"), ("none", "neither"), ("koi nahi", "neither"),
    ("कोई नहीं", "neither"), ("stop", "stop"), ("ruko", "stop"), ("bas", "stop"), ("रुको", "stop"), ("बस", "stop"),
    ("yes", None), ("no", None), ("maybe later", None),
])
def test_answer_words(text, word):
    assert cdsl_import.answer_word(text) == word


# ----- task 3: the command and the questions -------------------------------------------------------------------------

def test_no_read_before_yes(env, cdsl):
    ask(env, "import demat mails")
    assert friday_lines(env)[-1] == ALLOW_EN
    assert env.j.asks.current()["kind"] == "cdsl_allow"
    assert cdsl["scans"] == 0 and not portfolio_store.cdsl_allowed()
    ask(env, "no")
    assert friday_lines(env)[-1] == NOT_ALLOWED_EN
    assert cdsl["scans"] == 0 and not portfolio_store.cdsl_allowed()
    ask(env, "import demat mails")
    ask(env, "yes")
    assert cdsl["scans"] == 1 and portfolio_store.cdsl_allowed()
    assert questions(env)


def test_locked_reads_nothing(env, cdsl, locked):
    allow()
    locked["result"] = "cancelled"
    ask(env, "import demat mails")
    assert len(locked["calls"]) == 1
    assert friday_lines(env)[-1] == private_items.reply("unlock", "cancelled", False)
    assert cdsl["scans"] == 0 and env.j.asks.current() is None
    assert portfolio_store.waiting_companies() == []


def test_one_company_per_question(env, cdsl):
    cdsl["scan"] = Scan(["m1"], [(ISIN, BEL.name), (OTHER_ISIN, OTHER.name)], [])
    allow()
    ask(env, "import demat mails")
    assert len(questions(env)) == 1
    assert questions(env)[0]["text"].endswith(f"{BEL_LABEL}: watchlist or portfolio?")
    assert "ask_id" not in questions(env)[0]
    assert env.j.asks.current()["kind"] == "cdsl_company"
    ask(env, "neither")
    assert len(questions(env)) == 2
    assert questions(env)[1]["text"].endswith(f"{OTHER_LABEL}: watchlist or portfolio?")
    assert "ask_id" not in questions(env)[1]


def test_watchlist_sets_drop_watch(env, cdsl):
    allow()
    ask(env, "import demat mails")
    ask(env, "watchlist")
    watch = portfolio_store.watches()["NSE:BEL"]
    assert watch.reference == 2850.4 and watch.drop_percent == 10
    assert f"Following {BEL_LABEL}. I'll tell you if it falls 10% from 2,850.40." in friday_lines(env)[-1]


def test_watchlist_without_price_still_follows(env, cdsl):
    allow()
    cdsl["price"] = "error"
    ask(env, "import demat mails")
    ask(env, "watchlist")
    assert [f.isin for f in portfolio_store.followed()] == [ISIN]
    assert portfolio_store.watches() == {}
    assert f"Following {BEL_LABEL}. The drop alert is unavailable: I couldn't read a price." in friday_lines(env)[-1]


def test_portfolio_uses_change_flow_and_saves_only_on_yes(env, cdsl, portfolio, monkeypatch):
    cdsl["scan"] = Scan(["m1"], [(ISIN, BEL.name), (OTHER_ISIN, OTHER.name)], [])
    allow()
    ask(env, "import demat mails")
    ask(env, "portfolio")
    assert friday_lines(env)[-1] == f"{BEL_LABEL}: how many shares, in which account, at what average price?"
    assert [item.symbol for item in portfolio["saved"]] == ["NSE:BEL"]
    assert portfolio_store.holdings() == []
    change_model(monkeypatch, "set_holding", {"name": "BEL", "quantity": 50, "account": "1234"})
    ask(env, "50 shares in account 1234")
    assert env.j.asks.current()["kind"] == "portfolio_change"
    assert portfolio_store.holdings() == []
    ask(env, "yes")
    assert [(h.account, h.symbol, str(h.quantity)) for h in portfolio_store.holdings()] == [("1234", "NSE:BEL", "50")]
    assert friday_lines(env)[-1].endswith(f"{OTHER_LABEL}: watchlist or portfolio?")


def test_mail_quantity_never_saved(env, cdsl):
    allow()
    ask(env, "import demat mails")
    companies = portfolio_store.load()["follows"]["companies"]
    assert set(companies[ISIN]) == {"name", "symbol", "choice"}
    assert portfolio_store.holdings() == []


def test_neither_not_asked_again(env, cdsl):
    allow()
    ask(env, "import demat mails")
    ask(env, "neither")
    assert f"Okay, I won't ask about {BEL_LABEL} again." in friday_lines(env)[-1]
    ask(env, "import demat mails")
    assert len(questions(env)) == 1
    assert NO_MORE_EN in friday_lines(env)[-1]
    assert env.j.asks.current() is None


def test_other_words_leave_company_waiting(env, cdsl):
    allow()
    ask(env, "import demat mails")
    ask(env, "maybe later")
    assert env.j.asks.current() is None
    assert portfolio_store.waiting_companies() == [(ISIN, BEL.name)]
    ask(env, "import demat mails")
    assert len(questions(env)) == 2


def test_stop_says_so_and_keeps_company_waiting(env, cdsl):
    allow()
    ask(env, "import demat mails")
    ask(env, "stop")
    assert friday_lines(env)[-1] == STOPPED_EN
    assert waiting_isins() == [ISIN]


def test_lines_are_private(env, cdsl, monkeypatch):
    stored, logged = [], []
    monkeypatch.setattr(conversations, "append", lambda turn, **kwargs: stored.append(turn))
    monkeypatch.setattr(server.Friday, "log", lambda self, *a, **k: logged.append(a))
    allow()
    ask(env, "import demat mails")
    ask(env, "watchlist")
    assert stored and all(turn.get("private") is True for turn in stored)
    assert logged == []


def test_wrong_symbol_is_not_used(env, cdsl, monkeypatch):
    monkeypatch.setattr(cdsl_import, "symbol_for", REAL_SYMBOL_FOR)
    monkeypatch.setattr(settings, "local_model", lambda: "m")
    monkeypatch.setattr(local_chat, "request",
                        lambda path, body=None, timeout=10: {"choices": [{"message": {"content": "BEL"}}]})
    monkeypatch.setattr(quotes, "get", lambda symbols, sheet_id, now=None: {
        "NSE:BEL": Quote("NSE:BEL", 1.0, 0.0, "Other Company Ltd", None, "fresh")})
    allow()
    ask(env, "import demat mails")
    assert questions(env)[0]["text"].endswith(f"{BEL.name}: watchlist or portfolio?")
    ask(env, "portfolio")
    assert friday_lines(env)[-1].startswith(
        f"I couldn't find the NSE symbol for {BEL.name}, so I can't record it yet. It stays waiting.")
    assert portfolio_store.waiting_companies() == [(ISIN, BEL.name)]
    assert cdsl["scans"] == 1 and portfolio_store.followed() == []


def test_nothing_goes_to_cloud_engine(env, cdsl, portfolio, monkeypatch):
    monkeypatch.setattr(settings, "engine", lambda: "claude")
    allow()
    ask(env, "import demat mails")
    ask(env, "watchlist")
    assert portfolio["calls"] == {"claude": [], "local": [], "chatgpt": []}


def test_slot_ending_asks_the_next(env, cdsl, monkeypatch):
    # a short slot, and a wait after the turn: the slot ends only once Friday is idle again (see _cdsl_slot_end)
    monkeypatch.setattr(server, "CDSL_SLOT_SECONDS", 0.2)
    cdsl["scan"] = Scan(["m1"], [(ISIN, BEL.name), (OTHER_ISIN, OTHER.name)], [])
    allow()

    async def body():
        await asyncio.wait_for(env.j.handle("import demat mails", source="typed"), TIMEOUT)
        await asyncio.wait_for(env.j.handle("portfolio", source="typed"), TIMEOUT)
        await asyncio.sleep(0.6)
    run(env, body)
    assert env.j.cdsl_slot is None
    assert friday_lines(env)[-1] == f"{OTHER_LABEL}: watchlist or portfolio?"


def test_real_scan_asks_the_first_company(env, cdsl, monkeypatch):
    # the real scan over a faked Gmail: one mail with BEL's ISIN; the question names the company once
    monkeypatch.setattr(cdsl_import, "scan", REAL_SCAN)
    gmail_api(monkeypatch, {"m1": message(markup_with(table([row(name=f"{BEL.name} # EQUITY SHARES", isin=ISIN)])))})
    allow()
    ask(env, "import demat mails")
    assert len(questions(env)) == 1
    assert questions(env)[0]["text"].endswith(f"{BEL_LABEL}: watchlist or portfolio?")
    assert env.j.asks.current()["kind"] == "cdsl_company"
    assert env.j.asks.current()["isin"] == ISIN


def test_locked_during_symbol_lookup_says_no_name(env, cdsl, locked, monkeypatch):
    # the private items lock while the symbol lookup runs in its thread: no question is opened, no name is said
    cdsl["scan"] = Scan(["m1"], [(ISIN, BEL.name)], [])
    allow()
    locked["open"] = True

    def lookup_then_lock(name):
        locked["open"] = False
        return BEL

    monkeypatch.setattr(cdsl_import, "symbol_for", lookup_then_lock)
    ask(env, "import demat mails")
    assert env.j.asks.current() is None
    assert questions(env) == []
    assert all(BEL.name not in m.get("text", "") and "Bharat" not in m.get("text", "") for m in env.sent)
    assert all(BEL.name not in line for line in friday_lines(env))


def test_symbol_for_keeps_a_checked_symbol(monkeypatch):
    seen = {}

    def model(path, body=None, timeout=10):
        seen["body"] = body
        return {"choices": [{"message": {"content": "NSE:BEL"}}], "usage": {}}

    monkeypatch.setattr(local_chat, "request", model)
    monkeypatch.setattr(settings, "local_model", lambda: "m")
    monkeypatch.setattr(portfolio_store, "sheet_id", lambda: "sheet-test")
    monkeypatch.setattr(quotes, "get", lambda symbols, sheet_id, now=None: {
        "NSE:BEL": Quote("NSE:BEL", 2850.4, 1.2, "Bharat Electronics Ltd", None, "fresh")})
    assert REAL_SYMBOL_FOR(BEL.name) == Instrument("", "NSE:BEL", BEL.name)
    assert seen["body"]["chat_template_kwargs"] == {"enable_thinking": False}
    assert seen["body"]["temperature"] == 0


def test_symbol_for_failure_is_none(monkeypatch):
    def broken(path, body=None, timeout=10):
        raise local_chat.LocalError("Local model stopped.")

    monkeypatch.setattr(local_chat, "request", broken)
    monkeypatch.setattr(settings, "local_model", lambda: "m")
    assert REAL_SYMBOL_FOR(BEL.name) is None


# ----- task 4: the daily scan and its notice -------------------------------------------------------------------------

def test_daily_scan_only_when_allowed(env, cdsl):
    run(env, lambda: env.j._cdsl_tick())
    assert cdsl["scans"] == 0
    allow()
    run(env, lambda: env.j._cdsl_tick())
    assert cdsl["scans"] == 1
    run(env, lambda: env.j._cdsl_tick())
    assert cdsl["scans"] == 1


def test_notice_names_nothing_and_is_private(env, cdsl, monkeypatch):
    logged = []
    monkeypatch.setattr(server.Friday, "log", lambda self, *a, **k: logged.append(a))
    allow()
    run(env, lambda: env.j._cdsl_tick())
    assert friday_lines(env) == [NOTICE_EN]
    assert logged == []
    assert env.j.cdsl_notice is False


def test_notice_waits_while_muted(env, cdsl):
    allow()
    env.j.muted = True
    run(env, lambda: env.j._cdsl_tick())
    assert friday_lines(env) == [] and env.j.cdsl_notice is True
    env.j.muted = False
    run(env, lambda: env.j._cdsl_tick())
    assert friday_lines(env) == [NOTICE_EN]


@pytest.mark.parametrize("error", [RuntimeError("Bharat Electronics Limited leaked"),
                                   portfolio_store.StoreError("Bharat Electronics Limited leaked")])
def test_scan_error_is_logged_by_type_only(env, cdsl, caplog, error):
    allow()
    cdsl["scan"] = error
    caplog.set_level(logging.WARNING)
    run(env, lambda: env.j._cdsl_tick())
    assert type(error).__name__ in caplog.text
    assert "Bharat" not in caplog.text
    assert friday_lines(env) == []
