"""Portfolio questions on the local model: routing, the tool loop, the reply checks. The model, the quote sheet and the
securities list are replaced in every test; nothing here reaches llama-server, Google or the network."""

from datetime import datetime, timedelta, timezone

import pytest

import google_auth
import instruments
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
def no_lists_or_sheet(monkeypatch):
    """No securities list download, no sheet call: a test that needs them replaces these itself."""
    monkeypatch.setattr(instruments, "listed", lambda now=None: [])
    monkeypatch.setattr(portfolio_store, "sheet_id", lambda: "sheet-test")
    monkeypatch.setattr(google_auth, "sheet_read", lambda sheet_id, count: [])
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


def test_new_company_asks_first(model_says, quotes_say, listed_is):
    model_says(calls=[("stock_status", {"name": "BEL"})], then="")
    quotes_say("NSE:BEL", 2850.0)
    listed_is([BEL_ITEM])
    result = portfolio_chat.run("BEL share ka bhav", "weak", MODEL, True, True)
    assert result.confirm.symbol == "NSE:BEL" and not portfolio_store.known()


def test_several_listed_companies_give_choices_and_no_price(model_says, listed_is):
    listed = [Instrument("INE1", "NSE:RELIANCE", "Reliance Industries Limited"),
              Instrument("INE2", "NSE:RPOWER", "Reliance Power Limited")]
    listed_is(listed)
    model_says(calls=[("stock_status", {"name": "Reliance"})], then="")
    result = portfolio_chat.run("Reliance ka bhav", "strong", MODEL, True, True)
    assert result.confirm is None and [c.symbol for c in result.choices] == ["NSE:RELIANCE", "NSE:RPOWER"]
    assert not portfolio_store.known()


def test_unknown_name_is_unavailable(model_says, listed_is):
    listed_is([BEL_ITEM])
    model_says(calls=[("stock_status", {"name": "Zzzzq"})], then="")
    result = portfolio_chat.run("Zzzzq ka bhav", "strong", MODEL, True, True)
    assert result.confirm is None and not result.choices and "unavailable" in result.reply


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
    result = portfolio_chat.run("BEL ka haal", "strong", MODEL, True, True)
    assert "2850" not in result.reply and "2,850" not in result.reply
    assert "unavailable" in result.reply and "10:00" in result.reply


def test_sheet_name_must_share_the_first_word(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    quotes_say("NSE:BEL", 2850.0, name="Some Other Co")
    model_says(calls=[("stock_status", {"name": "BEL"})], then="")
    result = portfolio_chat.run("BEL ka haal", "strong", MODEL, True, True)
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


def test_list_error_does_not_escape(model_says, monkeypatch):
    def broken(now=None):
        raise OSError("disk gone")

    monkeypatch.setattr(instruments, "listed", broken)
    model_says(calls=[("stock_status", {"name": "BEL"})], then="")
    result = portfolio_chat.run("BEL ka haal", "strong", MODEL, True, True)
    assert "unavailable" in result.reply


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
    assert {t["function"]["name"] for t in sent[0]["tools"]} == {"stock_status", "market_status"}


def test_model_is_asked_at_most_three_rounds(model_says, quotes_say):
    portfolio_store.confirm(BEL_ITEM)
    quotes_say("NSE:BEL", 2850.0)
    sent = model_says(calls=[("stock_status", {"name": "BEL"})], then=None)
    portfolio_chat.run("BEL ka haal", "strong", MODEL, True, True)
    assert len(sent) == portfolio_chat.MAX_ROUNDS


def test_model_not_ready_for_tools(model_says, monkeypatch):
    model_says(content="", calls=[])
    monkeypatch.setattr(local_chat, "supports_tools", lambda model: False)
    assert "not ready" in portfolio_chat.run("mera portfolio", "strong", MODEL, True, True).reply
    assert portfolio_chat.run("share this joke", "weak", MODEL, True, True) is None



def test_full_company_name_is_taken_when_it_matches_one_listed_company(model_says, listed_is):
    listed_is([Instrument("INE2", "NSE:RELIANCE", "Reliance Industries Limited"),
               Instrument("INE3", "NSE:RPOWER", "Reliance Power Limited"),
               Instrument("INE4", "NSE:RINFRA", "Reliance Infrastructure Limited"),
               Instrument("INE5", "NSE:OTHER", "Industries Reliance Holdings Limited")])
    model_says(calls=[("stock_status", {"name": "Reliance Industries"})], then="")
    result = portfolio_chat.run("Reliance Industries ka bhav", "strong", MODEL, True, True)
    assert result.confirm is not None and result.confirm.symbol == "NSE:RELIANCE"


def test_clock_and_index_label_are_not_prices():
    facts = "BEL price 2850.00 change 1.20 percent as of 11:00 status fresh"
    assert not portfolio_chat.check_reply("BEL 11 percent upar", facts, "x")
    assert not portfolio_chat.check_reply("BEL 2850 as of 12:30", facts, "x")
    nifty = "NIFTY 50 price 25470.40 change 0.40 percent as of 11:00 status fresh"
    assert portfolio_chat.check_reply("Nifty 50 25,470.40 par hai, as of 11:00", nifty, "x")


def test_portfolio_turn_with_only_market_says_holdings_are_not_set_up(model_says, quotes_say):
    quotes_say("NSE:BEL", 2850.0)
    model_says(calls=[("market_status", {})], then="NIFTY 22,500.10 hai")
    result = portfolio_chat.run("aaj portfolio ka kya haal hai", "strong", MODEL, True, True)
    assert result.reply.startswith(portfolio_chat.HOLDINGS)
    assert "22,500.10" in result.reply

@pytest.fixture
def listed_is(monkeypatch):
    """Replaces instruments.listed with the given items."""
    def install(items):
        monkeypatch.setattr(instruments, "listed", lambda now=None: list(items))
    return install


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
    assert portfolio_chat.private_question("BEL ka bhav", "weak", [], bel)         # listed, with a price word
    assert not portfolio_chat.private_question("BEL kaisa hai", "weak", [], bel)   # listed, no price word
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


def test_locked_listed_company_with_price_word_asks(monkeypatch, listed_is, model_says):
    listed_is([BEL_ITEM])
    monkeypatch.setattr(instruments, "cached", lambda: [BEL_ITEM])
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
