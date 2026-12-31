"""Portfolio questions on the local model: routing, the tool loop, the reply checks. The model, the quote sheet and the
quote sheet are replaced in every test; nothing here reaches llama-server, Google or the network."""

from datetime import datetime, timedelta, timezone

import pytest

import google_auth
import local_chat
import portfolio_chat
import portfolio_store
import quotes
from instruments import Instrument
from quotes import Quote

IST = timezone(timedelta(hours=5, minutes=30))
BEL_ITEM = Instrument("INE000000001", "NSE:BEL", "Bharat Electronics Limited")
MODEL = "m"


@pytest.fixture(autouse=True)
def no_sheet(monkeypatch):
    """No sheet call: an empty sheet by default (no quote, no name). A test that needs a quote replaces quotes.get."""
    def empty(symbols, sheet_id, now=None):
        return {symbol: Quote(symbol, None, None, "", None, "unavailable") for symbol in symbols}

    monkeypatch.setattr(portfolio_store, "sheet_id", lambda: "sheet-test")
    monkeypatch.setattr(google_auth, "sheet_read", lambda sheet_id, count: [])
    monkeypatch.setattr(quotes, "get", empty)
    yield


@pytest.fixture
def model_says(monkeypatch):
    """Replaces local_chat.request. The first reply has the given content and tool calls ((name, arguments) pairs).
    With then given, the next reply has that content and no calls. Returns the list of request bodies sent."""
    sent = []

    def install(content="", calls=(), then=None):
        replies = [{"content": content, "calls": [(f"c{n}", name, args) for n, (name, args) in enumerate(calls, 1)]}]
        if then is not None:
            replies.append({"content": then, "calls": []})

        def fake(path, body=None, timeout=10):
            if path != "/v1/chat/completions":
                return {}
            sent.append(body)
            reply = replies[min(len(sent), len(replies)) - 1]
            message = {"content": reply["content"]}
            if reply["calls"]:
                message["tool_calls"] = [{"id": call_id, "function": {"name": name, "arguments": args}}
                                         for call_id, name, args in reply["calls"]]
            return {"choices": [{"message": message}], "usage": {}}

        monkeypatch.setattr(local_chat, "request", fake)
        monkeypatch.setattr(local_chat, "supports_tools", lambda model: True)
        return sent

    return install


@pytest.fixture
def quotes_say(monkeypatch):
    """Replaces quotes.get: the given symbol gets the given quote; NIFTY and SENSEX get fixed quotes."""
    def install(symbol, price, at="11:00", name="Bharat Electronics Ltd", status="fresh", change=1.2):
        moment = datetime(2026, 12, 30, int(at[:2]), int(at[3:]), tzinfo=IST)
        table = {symbol: Quote(symbol, price, change, name, moment, status),
                 quotes.NIFTY: Quote(quotes.NIFTY, 22500.1, 0.4, "NIFTY 50", moment, "fresh"),
                 quotes.SENSEX: Quote(quotes.SENSEX, 74000.5, 0.3, "SENSEX", moment, "fresh")}

        def fake(symbols, sheet_id, now=None):
            return {s: table[s] for s in list(symbols) + [quotes.NIFTY] if s in table}

        monkeypatch.setattr(quotes, "get", fake)

    return install


def test_levels():
    bel = [BEL_ITEM]
    assert portfolio_chat.match("BEL ka kya haal hai", bel, bel, False) == "strong"
    assert portfolio_chat.match("aaj portfolio kaisa hai", [], [], False) == "strong"
    assert portfolio_chat.match("market ka kya status hai", [], [], False) == "weak"
    assert portfolio_chat.match("what a lovely day", bel, bel, False) is None


def test_recent_makes_a_match_at_least_strong():
    listed = [Instrument("INE000000002", "NSE:RELIANCE", "Reliance Industries Limited")]
    assert portfolio_chat.match("reliance ka bhav", [], listed, False) == "weak"
    assert portfolio_chat.match("reliance ka bhav", [], listed, True) == "strong"
    assert portfolio_chat.match("what a lovely day", [], listed, True) is None


def test_common_words_do_not_route_a_listed_company():
    listed = [Instrument("INE000000003", "NSE:XYZ", "Some Power Limited"),
              Instrument("INE000000004", "NSE:ABC", "Gujarat India Limited")]
    assert portfolio_chat.match("limited india ka mausam kaisa hai", [], listed, False) is None
    assert portfolio_chat.match("ABC ka haal", [], listed, False) == "weak"
    assert portfolio_chat.match("XY ka haal", [], listed, False) is None


@pytest.mark.parametrize("reply,ok", [
    ("BEL ₹2,850 par hai", True), ("BEL २८५० par hai", True), ("BEL 2850.40 par hai", True),
    ("BEL 2870 par hai", False), ("BEL 2850 par hai, 5% upar", False)])
def test_numbers(reply, ok):
    assert portfolio_chat.check_reply(reply, "NSE:BEL price 2850.40 change 1.2", "BEL ka haal") is ok


def test_advice_is_rejected():
    assert not portfolio_chat.check_reply("Abhi khareed lo", "NSE:BEL price 2850", "BEL?")


def test_empty_reply_is_rejected():
    assert not portfolio_chat.check_reply("   ", "NSE:BEL price 2850", "BEL?")


def test_indian_grouping():
    assert portfolio_chat.indian(2850.4) == "2,850.40"
    assert portfolio_chat.indian(1234567.5) == "12,34,567.50"


def test_weak_without_tool_call_is_handed_back(model_says):
    model_says(content="hello", calls=[])
    assert portfolio_chat.run("share this joke", "weak", MODEL, True, True) is None


def test_strong_without_tool_call_stays_local(model_says):
    model_says(content="", calls=[])
    assert portfolio_chat.run("mera portfolio", "strong", MODEL, True, True).reply


def test_strong_without_tool_call_never_uses_the_models_text(model_says):
    model_says(content="Aapke paas BEL hai, 2850 par.", calls=[])
    reply = portfolio_chat.run("mera portfolio", "strong", MODEL, True, True).reply
    assert "BEL" not in reply and "2850" not in reply


def test_invented_number_is_replaced(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    quotes_say("NSE:BEL", 2850.0, at="11:00")
    model_says(calls=[("stock_status", {"name": "BEL"})], then="BEL 2999 par hai")
    result = portfolio_chat.run("BEL ka haal", "strong", MODEL, True, True)
    assert "2999" not in result.reply and "2,850" in result.reply and "11:00" in result.reply


def test_a_stock_read_uses_the_zerodha_price_when_chosen(model_says, quotes_say, monkeypatch):
    import brokers
    import settings
    from datetime import timedelta
    portfolio_store.confirm(BEL_ITEM)
    quotes_say("NSE:BEL", 2850.0, at="11:00")
    monkeypatch.setattr(settings, "price_broker", lambda: "zerodha")
    monkeypatch.setitem(brokers._TOKENS, "Zerodha", "TOKEN-Z")
    traded = datetime.now(IST) - timedelta(minutes=1)
    monkeypatch.setattr(brokers, "fetch_quotes", lambda key, symbols, transport=None: {"NSE:BEL": (406.3, 1.0, traded)})
    model_says(calls=[("stock_status", {"name": "BEL"})], then="BEL 2999 par hai")
    result = portfolio_chat.run("BEL ka haal", "strong", MODEL, True, True)
    assert "406" in result.reply and "2,850" not in result.reply


def test_new_company_is_looked_up_by_the_models_symbol_and_asks_first(model_says, quotes_say):
    quotes_say("NSE:BEL", 2850.0)
    model_says(calls=[("stock_status", {"name": "Bharat Electronics", "symbol": "NSE:BEL"})], then="")
    result = portfolio_chat.run("Bharat Electronics ka bhav", "weak", MODEL, False, True)
    assert result.confirm == Instrument("", "NSE:BEL", "Bharat Electronics Ltd")
    assert result.reply == ("Do you mean Bharat Electronics Ltd (BEL)? "
                            "Say yes to add it to your companies.")
    assert "2,850" not in result.reply and not portfolio_store.known()


def test_several_confirmed_companies_give_choices_and_no_price(model_says):
    portfolio_store.confirm(Instrument("INE1", "NSE:RELIANCE", "Reliance Industries Limited"))
    portfolio_store.confirm(Instrument("INE2", "NSE:RPOWER", "Reliance Power Limited"))
    model_says(calls=[("stock_status", {"name": "Reliance"})], then="")
    result = portfolio_chat.run("Reliance ka bhav", "strong", MODEL, True, True)
    assert result.confirm is None and [c.symbol for c in result.choices] == ["NSE:RELIANCE", "NSE:RPOWER"]
    assert "Reliance Power Limited (RPOWER)" in result.reply         # Hindi form: the same two names


def test_unknown_name_without_a_symbol_asks_for_its_symbol(model_says):
    model_says(calls=[("stock_status", {"name": "Zzzzq"})], then="")
    result = portfolio_chat.run("Zzzzq ka bhav", "strong", MODEL, False, True)
    assert result.confirm is None and not result.choices
    assert result.reply == "I couldn't find Zzzzq. Say its exchange symbol."
    assert not portfolio_store.known()


def test_not_found_reply_is_in_devanagari_when_hindi(model_says):
    model_says(calls=[("stock_status", {"name": "Zzzzq"})], then="")
    result = portfolio_chat.run("Zzzzq ka bhav", "strong", MODEL, True, True)
    assert result.reply == "मुझे Zzzzq नहीं मिला। उसका एक्सचेंज सिंबल बोलें।"


def test_symbol_is_normalised_bare_means_nse_and_upper_case(model_says, quotes_say):
    quotes_say("NSE:BEL", 2850.0)
    model_says(calls=[("stock_status", {"name": "Bharat Electronics", "symbol": " bel "})], then="")
    result = portfolio_chat.run("Bharat Electronics ka bhav", "weak", MODEL, False, True)
    assert result.confirm.symbol == "NSE:BEL"


def test_spoken_symbol_is_used_when_the_model_gives_none(model_says, quotes_say):
    quotes_say("NSE:BEL", 2850.0)
    model_says(calls=[("stock_status", {"name": "BEL"})], then="")
    result = portfolio_chat.run("BEL ka bhav", "weak", MODEL, False, True)
    assert result.confirm.symbol == "NSE:BEL"


def test_spoken_six_digits_are_a_bse_code(model_says, quotes_say):
    quotes_say("BOM:500049", 2850.0, name="Bharat Electronics Ltd")
    model_says(calls=[("stock_status", {"name": "500049"})], then="")
    result = portfolio_chat.run("500049 ka bhav", "weak", MODEL, False, True)
    assert result.confirm.symbol == "BOM:500049"
    assert result.reply == "Do you mean Bharat Electronics Ltd? Say yes to add it to your companies."


@pytest.mark.parametrize("bad", ["BSE:500049", "NSE:BE L", "NSE:BEL;X", "NSE:", "NSE:BEL\n=IMPORTDATA"])
def test_a_symbol_that_fails_the_check_is_not_looked_up_or_written(model_says, monkeypatch, bad):
    asked = []
    monkeypatch.setattr(quotes, "get", lambda symbols, sheet_id, now=None: asked.append(list(symbols)) or {})
    model_says(calls=[("stock_status", {"name": "Bharat Electronics", "symbol": bad})], then="")
    result = portfolio_chat.run("Bharat Electronics ka bhav", "strong", MODEL, False, True)
    assert result.reply == "I couldn't find Bharat Electronics. Say its exchange symbol."
    assert result.confirm is None and asked == []


def test_sheet_with_no_name_for_the_symbol_is_not_found(model_says, quotes_say):
    quotes_say("NSE:BEL", 2850.0, name="")
    model_says(calls=[("stock_status", {"name": "Bharat Electronics", "symbol": "NSE:BEL"})], then="")
    result = portfolio_chat.run("Bharat Electronics ka bhav", "strong", MODEL, False, True)
    assert result.confirm is None and "couldn't find" in result.reply and "2,850" not in result.reply


def test_a_sheet_error_during_the_lookup_is_said_plainly(model_says, monkeypatch):
    def broken(symbols, sheet_id, now=None):
        raise google_auth.GoogleError("Google didn't answer.")

    monkeypatch.setattr(quotes, "get", broken)
    model_says(calls=[("stock_status", {"name": "Bharat Electronics", "symbol": "NSE:BEL"})], then="")
    result = portfolio_chat.run("Bharat Electronics ka bhav", "strong", MODEL, False, True)
    assert result.confirm is None and "Google didn't answer." in result.reply


def test_a_confirmed_symbol_resolves_without_a_second_ask(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    quotes_say("NSE:BEL", 2850.0)
    model_says(calls=[("stock_status", {"name": "Bharat Wire", "symbol": "NSE:BEL"})], then="BEL 2850 par hai")
    result = portfolio_chat.run("Bharat Wire ka bhav", "strong", MODEL, True, True)
    assert result.confirm is None and "2850" in result.reply and "11:00" in result.reply


def test_the_symbol_argument_is_offered_to_the_tools_and_not_required():
    tools = [portfolio_chat.STOCK_TOOL, portfolio_chat.SET_HOLDING_TOOL, portfolio_chat.SET_LEVELS_TOOL,
             portfolio_chat.WATCH_TOOL, portfolio_chat.UNWATCH_TOOL]
    for tool in tools:
        parameters = tool["function"]["parameters"]
        assert parameters["properties"]["symbol"]["type"] == "string"
        assert "required" not in parameters or "symbol" not in parameters["required"]


def test_confirmed_company_is_used_without_asking(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    quotes_say("NSE:BEL", 2850.0)
    model_says(calls=[("stock_status", {"name": "BEL"})], then="BEL 2850 par hai")
    result = portfolio_chat.run("BEL ka haal", "strong", MODEL, True, True)
    assert result.confirm is None and "2850" in result.reply and "11:00" in result.reply


def test_stale_quote_gives_no_price_but_its_time(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    quotes_say("NSE:BEL", 2850.0, at="10:00", status="stale")
    model_says(calls=[("stock_status", {"name": "BEL"})], then="BEL 2850 par hai")
    result = portfolio_chat.run("BEL ka haal", "strong", MODEL, False, True)
    assert "2850" not in result.reply and "2,850" not in result.reply
    assert "unavailable" in result.reply and "10:00" in result.reply


def test_sheet_name_must_share_the_first_word(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    quotes_say("NSE:BEL", 2850.0, name="Some Other Co")
    model_says(calls=[("stock_status", {"name": "BEL"})], then="")
    result = portfolio_chat.run("BEL ka haal", "strong", MODEL, False, True)
    assert "2,850" not in result.reply and "unavailable" in result.reply


def test_etf_skips_the_sheet_name_check(model_says, quotes_say):
    etf = Instrument("INE9", "NSE:LIQUIDBEES", "Nippon India ETF Liquid BeES", etf=True)
    portfolio_store.confirm(etf)
    quotes_say("NSE:LIQUIDBEES", 1000.0, name="LIQUIDBEES", change=0.1)
    model_says(calls=[("stock_status", {"name": "liquid bees"})], then="")
    result = portfolio_chat.run("liquid bees ka bhav", "strong", MODEL, True, True)
    assert "1,000.00" in result.reply


def test_sheet_error_is_said_plainly_and_does_not_escape(model_says, monkeypatch):
    portfolio_store.confirm(BEL_ITEM)

    def broken(symbols, sheet_id, now=None):
        raise google_auth.GoogleError("Google didn't answer.")

    monkeypatch.setattr(quotes, "get", broken)
    model_says(calls=[("stock_status", {"name": "BEL"})], then="")
    result = portfolio_chat.run("BEL ka haal", "strong", MODEL, True, True)
    assert "Google didn't answer." in result.reply


def test_locked_shows_no_stock(model_says):
    result = portfolio_chat.run("BEL ka haal", "strong", MODEL, True, False)
    assert "BEL" not in result.reply and "unlock" in result.reply.lower()


def test_locked_market_is_answered_with_the_market_tool_only(model_says, quotes_say):
    quotes_say("NSE:BEL", 2850.0)
    sent = model_says(calls=[("market_status", {})], then="NIFTY 22,500.10 hai")
    result = portfolio_chat.run("market ka status", "weak", MODEL, True, False)
    assert {t["function"]["name"] for t in sent[0]["tools"]} == {"market_status", "unlock_private_items"}
    assert "22,500.10" in result.reply


def test_no_web_tool_is_offered(model_says):
    sent = model_says(content="", calls=[])
    portfolio_chat.run("mera portfolio", "strong", MODEL, True, True)
    assert {t["function"]["name"] for t in sent[0]["tools"]} == NAMES_UNLOCKED


def test_model_is_asked_at_most_three_rounds(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    quotes_say("NSE:BEL", 2850.0)
    sent = model_says(calls=[("stock_status", {"name": "BEL"})], then=None)
    portfolio_chat.run("BEL ka haal", "strong", MODEL, True, True)
    assert len(sent) == portfolio_chat.MAX_ROUNDS


def test_model_not_ready_for_tools(model_says, monkeypatch):
    model_says(content="", calls=[])
    monkeypatch.setattr(local_chat, "supports_tools", lambda model: False)
    assert "not ready" in portfolio_chat.run("mera portfolio", "strong", MODEL, False, True).reply
    assert portfolio_chat.run("share this joke", "weak", MODEL, True, True) is None



def test_full_company_name_is_taken_when_it_matches_one_confirmed_company(model_says, quotes_say):
    for item in [Instrument("INE2", "NSE:RELIANCE", "Reliance Industries Limited"),
                 Instrument("INE3", "NSE:RPOWER", "Reliance Power Limited"),
                 Instrument("INE4", "NSE:RINFRA", "Reliance Infrastructure Limited"),
                 Instrument("INE5", "NSE:OTHER", "Industries Reliance Holdings Limited")]:
        portfolio_store.confirm(item)
    quotes_say("NSE:RELIANCE", 1400.0, name="Reliance Industries Ltd")
    model_says(calls=[("stock_status", {"name": "Reliance Industries"})], then="")
    result = portfolio_chat.run("Reliance Industries ka bhav", "strong", MODEL, True, True)
    assert result.confirm is None and "1,400.00" in result.reply


def test_clock_and_index_label_are_not_prices():
    facts = "BEL price 2850.00 change 1.20 percent as of 11:00 status fresh"
    assert not portfolio_chat.check_reply("BEL 11 percent upar", facts, "x")
    assert not portfolio_chat.check_reply("BEL 2850 as of 12:30", facts, "x")
    nifty = "NIFTY 50 price 25470.40 change 0.40 percent as of 11:00 status fresh"
    assert portfolio_chat.check_reply("Nifty 50 25,470.40 par hai, as of 11:00", nifty, "x")


def test_portfolio_turn_with_only_market_says_holdings_are_not_set_up(model_says, quotes_say):
    quotes_say("NSE:BEL", 2850.0)
    model_says(calls=[("market_status", {})], then="NIFTY 22,500.10 hai")
    result = portfolio_chat.run("aaj portfolio ka kya haal hai", "strong", MODEL, False, True)
    assert result.reply.startswith(portfolio_chat.NONE_HELD[0])
    assert "22,500.10" in result.reply

# ----- v0.2.74: ask to unlock, Sensex, no status word in the reply -----------

def test_facts_carry_no_status_word():
    moment = datetime(2026, 12, 30, 11, 6, tzinfo=IST)
    for status in ["fresh", "closed", "stale"]:
        shown = portfolio_chat._Shown("BEL", Quote("NSE:BEL", 2850.4, 1.2, "BEL", moment, status))
        fact = portfolio_chat._fact(shown).lower().replace(",", " ").split()
        assert not {"fresh", "stale", "status"} & set(fact), status


def test_model_reply_with_status_word_is_not_said(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    quotes_say("NSE:BEL", 2850.0, at="11:06")
    model_says(calls=[("stock_status", {"name": "BEL"})], then="BEL 2850 as of 11:06 status fresh")
    reply = portfolio_chat.run("BEL ka haal", "strong", MODEL, True, True).reply
    assert "status" not in reply.lower() and "fresh" not in reply.lower()
    assert "BEL: ₹2,850.00" in reply and "as of 11:06" in reply


def test_check_reply_refuses_fresh_stale_and_status_words():
    facts = "NSE:BEL price 2850.40 change 1.2 as of 11:06"
    assert not portfolio_chat.check_reply("BEL 2850 as of 11:06 status fresh", facts, "x")
    assert not portfolio_chat.check_reply("BEL 2850 as of 11:06, fresh", facts, "x")
    assert not portfolio_chat.check_reply("BEL 2850 as of 11:06 is stale", facts, "x")
    assert portfolio_chat.check_reply("BEL 2850 as of 11:06", facts, "x")


def test_hindi_question_detection():
    assert portfolio_chat.hindi_question("Sensex ka price")
    assert portfolio_chat.hindi_question("मेरा पोर्टफोलियो")
    assert portfolio_chat.hindi_question("BEL kitna hai")
    assert not portfolio_chat.hindi_question("what is the price of rice")
    assert not portfolio_chat.hindi_question("portfolio in English")


def test_private_question_rules():
    bel = [BEL_ITEM]
    assert portfolio_chat.private_question("mera portfolio", "strong", [], [])
    assert portfolio_chat.private_question("BEL ka haal", "weak", bel, [])         # a confirmed company
    assert not portfolio_chat.private_question("BEL ka bhav", "weak", [], [])     # a new company is not routed by name
    assert not portfolio_chat.private_question("Sensex ka price", "strong", [], [])
    assert not portfolio_chat.private_question("market ka status", "strong", [], [])


def test_locked_strong_question_asks_in_its_language(monkeypatch, model_says):
    monkeypatch.setattr(quotes, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("read")))
    portfolio_store.confirm(BEL_ITEM)
    hindi = portfolio_chat.run("BEL ka haal", "strong", MODEL, True, False)
    assert hindi.ask == "unlock" and hindi.reply == portfolio_chat.UNLOCK_ASK[1]
    assert "BEL" not in hindi.reply and "2,850" not in hindi.reply
    english = portfolio_chat.run("what is my portfolio", "strong", MODEL, False, False)
    assert english.ask == "unlock" and english.reply == portfolio_chat.UNLOCK_ASK[0]


def test_locked_confirmed_company_with_price_word_asks(monkeypatch, model_says):
    portfolio_store.confirm(BEL_ITEM)
    model_says(content="", calls=[])
    monkeypatch.setattr(quotes, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("read")))
    assert portfolio_chat.run("BEL ka bhav", "weak", MODEL, True, False).ask == "unlock"


def test_locked_sensex_price_is_answered(model_says, quotes_say):
    quotes_say("NSE:BEL", 2850.0)
    model_says(calls=[("market_status", {})], then="SENSEX 74,000.50 hai")
    sensex = portfolio_chat.run("Sensex ka price", "strong", MODEL, True, False)
    assert sensex.ask == "" and "74,000.50" in sensex.reply


def test_locked_market_status_is_answered(model_says, quotes_say):
    quotes_say("NSE:BEL", 2850.0)
    sent = model_says(calls=[("market_status", {})], then="NIFTY 22,500.10 hai")
    market = portfolio_chat.run("market ka status", "strong", MODEL, True, False)
    assert market.ask == "" and "22,500.10" in market.reply
    assert {t["function"]["name"] for t in sent[0]["tools"]} == {"market_status", "unlock_private_items"}


def test_near_sensex_detects_a_near_miss_only_with_a_price_word():
    assert portfolio_chat.near_sensex("can six ka price hai", [])
    assert portfolio_chat.near_sensex("sun sex ka price", [])
    assert portfolio_chat.near_sensex("sansex ka bhav", [])
    assert not portfolio_chat.near_sensex("Sensex ka price", [])
    assert not portfolio_chat.near_sensex("सेंसेक्स का भाव", [])
    assert not portfolio_chat.near_sensex("can six", [])
    assert not portfolio_chat.near_sensex("what is the price of rice", [])
    assert not portfolio_chat.near_sensex("portfolio sun sex ka price", [])
    assert not portfolio_chat.near_sensex("BEL sun sex ka price", [BEL_ITEM])


def test_unlock_yes_sentences():
    for text in ["unlock", "yes unlock", "haan kholo", "हाँ खोलो", "हां खोलो", "खोलो", "kholo", "unlock karo",
                 "unlock करो", "Unlock private items.", "open private items"]:
        assert portfolio_chat.unlock_yes(text), text
    assert not portfolio_chat.unlock_yes("no")
    assert not portfolio_chat.unlock_yes("unlock the mail")


def test_sensex_reads_only_the_sensex_row_and_no_model(monkeypatch, quotes_say):
    quotes_say("NSE:BEL", 2850.0)
    monkeypatch.setattr(local_chat, "request", lambda *a, **k: (_ for _ in ()).throw(AssertionError("model")))
    result = portfolio_chat.sensex()
    assert "74,000.50" in result.reply and "NIFTY" not in result.reply and "NIFTY" not in result.table
    assert "SENSEX" in result.table


def test_sensex_failure_is_said_plainly(monkeypatch):
    def broken(symbols, sheet_id, now=None):
        raise google_auth.GoogleError("Google didn't answer.")

    monkeypatch.setattr(quotes, "get", broken)
    assert "Google didn't answer." in portfolio_chat.sensex().reply


def test_model_unlock_tool_adds_an_ask_on_a_question_code_did_not_call_private(model_says):
    model_says(calls=[("unlock_private_items", {"reason": "needed_to_answer"})], then="")
    result = portfolio_chat.run("market ka status", "weak", MODEL, True, False)
    assert result.ask == "unlock" and result.reply == portfolio_chat.UNLOCK_ASK[1]


def test_private_question_is_asked_even_when_the_model_ignores_the_tool(model_says, monkeypatch):
    model_says(content="Sure, here it is.", calls=[])
    monkeypatch.setattr(quotes, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("read")))
    result = portfolio_chat.run("mera portfolio", "strong", MODEL, False, False)
    assert result.ask == "unlock" and result.reply == portfolio_chat.UNLOCK_ASK[0]


def test_locked_model_is_offered_the_unlock_tool(model_says):
    sent = model_says(content="", calls=[])
    portfolio_chat.run("market ka status", "weak", MODEL, True, False)
    assert {t["function"]["name"] for t in sent[0]["tools"]} == {"market_status", "unlock_private_items"}


@pytest.mark.parametrize("text", [
    "Reliance ko daily track karoge? 10% niche aye to bata dena", "mere paas 50 BEL hai",
    "BEL ka sell target 450 rakho", "add 50 BEL to account 1234", "BEL 450 pe aaye to yaad dilana",
    "BEL ka buy price kya tha", "average price batao", "meri watchlist dikhao", "10 shares BEL", "50 शेयर BEL",
    "BEL 5% niche aaye to batana", "BEL 450 पर आए तो बताना"])
def test_change_requests_are_strong_with_no_company_list(text):
    assert portfolio_chat.change_request(text)
    assert portfolio_chat.match(text, [], [], False) == "strong"


@pytest.mark.parametrize("text", [
    "what time is it", "set a timer for 10 minutes", "remind me at 5 pe", "my account balance",
    "mere paas time nahi hai", "keep track of the time", "Nifty down 2%", "what a lovely day"])
def test_ordinary_sentences_are_not_change_requests(text):
    assert not portfolio_chat.change_request(text)
    assert portfolio_chat.match(text, [], [], False) != "strong"


@pytest.mark.parametrize("text", [
    "मेरे पास 50 BEL है", "मेरे पास ५० शेयर हैं", "BEL का खरीद भाव 300 रखो", "BEL का बेचने का लक्ष्य 450 रखो",
    "BEL का सेल टारगेट 450", "खाता 1234 में BEL जोड़ो", "BEL 450 पर आए तो बताना", "10% गिरे तो बताना"])
def test_devanagari_change_requests_are_strong_with_no_company_list(text):
    assert portfolio_chat.change_request(text)
    assert portfolio_chat.match(text, [], [], False) == "strong"


@pytest.mark.parametrize("text", ["मेरे पास समय नहीं है", "बाज़ार 2% नीचे क्यों है", "मेरा बैंक खाता", "आज क्या हाल है"])
def test_devanagari_ordinary_sentences_are_not_change_requests(text):
    assert not portfolio_chat.change_request(text)
    assert portfolio_chat.match(text, [], [], False) != "strong"


def test_what_time_is_it_is_not_routed():
    assert portfolio_chat.match("what time is it", [], [], False) is None


def test_change_request_is_private_even_when_weak_and_unlisted():
    assert portfolio_chat.private_question("mere paas 50 BEL hai", "weak", [], [])
    assert not portfolio_chat.private_question("what time is it", "weak", [], [])


def test_check_reply_bound_rejects_a_price_beside_the_wrong_company():
    facts = {"BEL": "BEL price 450.00 change 1.00 percent as of 11:00",
             "RELIANCE": "RELIANCE price 2850.40 change 0.50 percent as of 11:00"}
    assert not portfolio_chat.check_reply_bound("RELIANCE is at 450 today.", facts)
    assert not portfolio_chat.check_reply_bound("RELIANCE 450.00 and BEL 2850.40.", facts)


def test_check_reply_bound_accepts_each_company_with_its_own_number():
    facts = {"BEL": "BEL price 450.00 change 1.00 percent as of 11:00",
             "RELIANCE": "RELIANCE price 2850.40 change 0.50 percent as of 11:00"}
    assert portfolio_chat.check_reply_bound(
        "BEL is at 450.00 as of 11:00. RELIANCE is at 2850.40 as of 11:00. Here are both.", facts)


def test_check_reply_bound_refuses_a_numbered_sentence_naming_no_stock_when_two_are_shown():
    facts = {"BEL": "BEL price 450.00 change 1.00 percent as of 11:00",
             "RELIANCE": "RELIANCE price 2850.40 change 0.50 percent as of 11:00"}
    assert not portfolio_chat.check_reply_bound("The price is 450.00.", facts)


def test_check_reply_bound_with_one_fact_needs_no_name():
    facts = {"BEL": "BEL price 450.00 change 1.00 percent as of 11:00"}
    assert portfolio_chat.check_reply_bound("It is 450.00 as of 11:00.", facts)


def test_result_with_two_shown_drops_a_model_sentence_that_binds_a_number_to_the_wrong_company():
    def shown(label, price):
        moment = datetime(2026, 12, 30, 11, 0, tzinfo=IST)
        return portfolio_chat._Shown(label, Quote(f"NSE:{label}", price, 1.0, label, moment, "fresh"))

    turn = portfolio_chat._Turn()
    turn._add(shown("BEL", 450.0))
    turn._add(shown("RELIANCE", 2850.4))
    result = turn.result("RELIANCE is at 450.00 as of 11:00.", "x")
    assert "RELIANCE is at 450" not in result.reply
    assert "BEL:" in result.reply and "RELIANCE:" in result.reply


# ----- Task 7: summary and change tools in the local loop --------------------

NAMES_UNLOCKED = {"stock_status", "market_status", "portfolio_summary", "set_holding", "set_levels", "watch", "unwatch"}


def _names(sent):
    return {t["function"]["name"] for t in sent[0]["tools"]}


def test_locked_tools_are_only_market_and_unlock(model_says):
    sent = model_says(content="", calls=[])
    portfolio_chat.run("market ka status", "weak", MODEL, False, False)
    assert _names(sent) == {"market_status", "unlock_private_items"}


def test_unlocked_offers_the_summary_and_change_tools(model_says):
    sent = model_says(content="", calls=[])
    portfolio_chat.run("mera portfolio", "strong", MODEL, False, True)
    assert _names(sent) == NAMES_UNLOCKED


def test_summary_tool_gives_the_computed_total_not_the_models_words(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    portfolio_store.set_holding(BEL_ITEM, "1234", 50, "Zerodha")
    quotes_say("NSE:BEL", 2850.4, at="11:00")
    model_says(calls=[("portfolio_summary", {})], then="Total is 99999, great.")
    reply = portfolio_chat.run("mera portfolio kaisa hai", "strong", MODEL, False, True).reply
    assert "Total value ₹1,42,520.00, as of 11:00." in reply
    assert "99999" not in reply and "great" not in reply


def test_summary_without_holdings_says_how_to_add_one(model_says):
    model_says(calls=[("portfolio_summary", {})], then="You have 3 shares.")
    reply = portfolio_chat.run("mera portfolio", "strong", MODEL, False, True).reply
    assert reply == portfolio_chat.NONE_HELD[0]


def test_model_sentence_about_a_level_is_never_said(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    portfolio_store.set_holding(BEL_ITEM, "1234", 50, "Zerodha")
    portfolio_store.set_levels(BEL_ITEM, None, 3000.0)
    quotes_say("NSE:BEL", 2850.0, at="11:00")
    model_says(calls=[("stock_status", {"name": "BEL"})], then="BEL is above your sell price")
    reply = portfolio_chat.run("BEL ka haal", "strong", MODEL, False, True).reply
    assert "above" not in reply.lower()
    assert "Your sell price is ₹3,000.00. The price is below it (-5.00%)." in reply
    assert "You have 50 shares." in reply


def test_two_change_calls_give_one_list_and_write_nothing(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    portfolio_store.set_holding(BEL_ITEM, "1234", 10, "Zerodha")
    quotes_say("NSE:BEL", 2850.0)
    model_says(calls=[("set_holding", {"name": "BEL", "quantity": 50}),
                      ("set_levels", {"name": "BEL", "sell": 450})], then="")
    result = portfolio_chat.run("mere paas 50 BEL hai, BEL ka sell target 450 rakho", "strong", MODEL, False, True)
    assert [c.kind for c in result.changes] == ["holding", "levels"]
    assert result.ask == "" and "10 now, 50 after this" in result.reply
    assert [h.quantity for h in portfolio_store.holdings()] == [10]
    assert portfolio_store.levels() == {}


def test_one_change_call_is_collected(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    portfolio_store.set_holding(BEL_ITEM, "1234", 10, "Zerodha")
    quotes_say("NSE:BEL", 2850.0)
    model_says(calls=[("set_holding", {"name": "BEL", "quantity": 50})], then="")
    result = portfolio_chat.run("mere paas 50 BEL hai", "strong", MODEL, False, True)
    assert len(result.changes) == 1 and result.changes[0].kind == "holding"


def test_locked_change_asks_to_unlock_and_calls_no_model(model_says):
    sent = model_says(calls=[("set_holding", {"name": "BEL", "quantity": 50})])
    result = portfolio_chat.run("mere paas 50 BEL hai", "strong", MODEL, False, False)
    assert result.ask == "unlock" and sent == [] and result.changes == []


def test_missing_account_with_two_stored_asks_which_account(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    portfolio_store.set_holding(BEL_ITEM, "1234", 10, "Zerodha")
    portfolio_store.set_holding(BEL_ITEM, "5678", 5, "Groww")
    quotes_say("NSE:BEL", 2850.0)
    model_says(calls=[("set_holding", {"name": "BEL", "quantity": 50})], then="")
    result = portfolio_chat.run("mere paas 50 BEL hai", "strong", MODEL, False, True)
    assert result.ask == "account" and len(result.changes) == 1 and result.changes[0].account == ""
    assert "last four digits" in result.reply and "Save" not in result.reply


def test_missing_account_asks_in_hindi_when_hinglish(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    portfolio_store.set_holding(BEL_ITEM, "1234", 10, "Zerodha")
    portfolio_store.set_holding(BEL_ITEM, "5678", 5, "Groww")
    quotes_say("NSE:BEL", 2850.0)
    model_says(calls=[("set_holding", {"name": "BEL", "quantity": 50})], then="")
    result = portfolio_chat.run("मेरे पास 50 BEL शेयर हैं", "strong", MODEL, True, True)
    assert result.ask == "account" and result.reply == portfolio_chat.ACCOUNT_ASK[1]


def test_readback_is_the_code_line_with_save_question(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    portfolio_store.set_holding(BEL_ITEM, "1234", 10, "Zerodha")
    quotes_say("NSE:BEL", 2850.0)
    model_says(calls=[("set_holding", {"name": "BEL", "quantity": 50})], then="I saved 50 shares for you.")
    result = portfolio_chat.run("mere paas 50 BEL hai", "strong", MODEL, False, True)
    assert result.ask == "" and result.reply.endswith("Save?") and "saved" not in result.reply.lower()
    assert result.changes[0].quantity == 50


def test_refused_change_ends_the_turn_with_its_sentence_and_no_changes(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    quotes_say("NSE:BEL", 2850.0)
    model_says(calls=[("set_holding", {"name": "BEL", "quantity": 75})], then="")
    result = portfolio_chat.run("mere paas 50 BEL hai", "strong", MODEL, False, True)
    assert result.changes == [] and result.ask == ""
    assert result.reply == "I didn't hear 75 in what you said. Say the number again in digits."


def test_refused_change_is_said_in_hindi_when_hinglish(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    quotes_say("NSE:BEL", 2850.0)
    model_says(calls=[("set_holding", {"name": "BEL", "quantity": 75})], then="")
    result = portfolio_chat.run("मेरे पास 50 BEL शेयर हैं", "strong", MODEL, True, True)
    assert result.changes == [] and "75" in result.reply and "मैंने" in result.reply


def test_unconfirmed_company_in_a_change_asks_do_you_mean_first(model_says, quotes_say):
    quotes_say("NSE:BEL", 2850.0, name="Bharat Electronics Ltd")
    model_says(calls=[("set_holding", {"name": "Bharat Electronics", "symbol": "NSE:BEL", "quantity": 50})], then="")
    result = portfolio_chat.run("mere paas 50 Bharat Electronics hai", "strong", MODEL, False, True)
    assert result.confirm.symbol == "NSE:BEL" and result.changes == []
    assert result.reply.startswith("Do you mean Bharat Electronics Ltd (BEL)?")
    assert portfolio_store.holdings() == []


def test_unfound_company_in_a_change_is_not_changed(model_says):
    model_says(calls=[("set_holding", {"name": "Zzzzq", "quantity": 50})], then="")
    result = portfolio_chat.run("mere paas 50 Zzzzq hai", "strong", MODEL, False, True)
    assert result.changes == [] and result.reply == "I couldn't find Zzzzq. Say its exchange symbol."


def test_confirmed_company_in_a_change_is_proposed_after_the_yes(model_says, quotes_say):
    # the yes saves the company, then the same request is read again: no second question
    portfolio_store.confirm(BEL_ITEM)
    quotes_say("NSE:BEL", 2850.0)
    model_says(calls=[("set_holding", {"name": "Bharat Electronics", "quantity": 50})], then="")
    result = portfolio_chat.run("mere paas 50 Bharat Electronics hai", "strong", MODEL, False, True)
    assert result.confirm is None and [c.kind for c in result.changes] == ["holding"]


def test_hindi_stale_quote_gives_a_devanagari_unavailable_line(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    quotes_say("NSE:BEL", 2850.0, at="10:00", status="stale")
    model_says(calls=[("stock_status", {"name": "BEL"})], then="")
    result = portfolio_chat.run("BEL ka haal", "strong", MODEL, True, True)
    assert "उपलब्ध नहीं" in result.reply and "2,850" not in result.reply


def test_hindi_not_ready_line(model_says, monkeypatch):
    model_says(content="", calls=[])
    monkeypatch.setattr(local_chat, "supports_tools", lambda model: False)
    assert portfolio_chat.run("mera portfolio", "strong", MODEL, True, True).reply == portfolio_chat.NOT_READY[1]


def test_summary_tool_names_an_unavailable_company_and_leaves_it_out_of_the_total(model_says, quotes_say, monkeypatch):
    portfolio_store.confirm(BEL_ITEM)
    portfolio_store.set_holding(BEL_ITEM, "1234", 50, "Zerodha")
    portfolio_store.set_holding(RELI_ITEM, "1234", 4, "Zerodha")
    quotes_say("NSE:BEL", 2850.0, at="11:00")
    model_says(calls=[("portfolio_summary", {})], then="")
    reply = portfolio_chat.run("mera portfolio", "strong", MODEL, False, True).reply
    assert "Total value ₹1,42,500.00, as of 11:00." in reply
    assert "Unavailable: Reliance Industries Limited. They are left out of the total." in reply


RELI_ITEM = Instrument("INE000000002", "NSE:RELIANCE", "Reliance Industries Limited")


def test_held_company_without_levels_gives_its_price(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    portfolio_store.set_holding(BEL_ITEM, "1234", 50, "Zerodha")
    quotes_say("NSE:BEL", 2850.0, at="11:00")
    model_says(calls=[("stock_status", {"name": "BEL"})], then="")
    reply = portfolio_chat.run("BEL ka haal", "strong", MODEL, False, True).reply
    assert "2,850.00" in reply and "11:00" in reply and "You have 50 shares." in reply


def test_set_holding_requires_only_the_name():
    assert portfolio_chat.SET_HOLDING_TOOL["function"]["parameters"]["required"] == ["name"]


def test_buy_price_only_change_is_proposed_without_a_quantity(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    portfolio_store.set_holding(BEL_ITEM, "1234", 10, "Zerodha")
    quotes_say("NSE:BEL", 2850.0)
    model_says(calls=[("set_holding", {"name": "BEL", "buy_price": 2800})], then="")
    result = portfolio_chat.run("BEL ka buy price 2800 hai", "strong", MODEL, False, True)
    assert len(result.changes) == 1 and result.changes[0].quantity is None and result.changes[0].buy == 2800.0
    assert result.ask == "" and "2,800.00" in result.reply


def test_identical_change_repeated_by_the_model_is_collected_once(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    portfolio_store.set_holding(BEL_ITEM, "1234", 10, "Zerodha")
    quotes_say("NSE:BEL", 2850.0)
    model_says(calls=[("set_holding", {"name": "BEL", "quantity": 50}),
                      ("set_holding", {"name": "BEL", "quantity": 50})], then="")
    result = portfolio_chat.run("mere paas 50 BEL hai", "strong", MODEL, False, True)
    assert len(result.changes) == 1
    assert result.reply.count("after this") == 1


