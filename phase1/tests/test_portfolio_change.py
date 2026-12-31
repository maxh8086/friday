"""Change proposals: every number checked against what the user said, read back, and written only by apply()."""

from datetime import datetime
from decimal import Decimal

import pytest

import portfolio_change as pc
import portfolio_store
from instruments import Instrument
from quotes import IST, Quote

BEL = Instrument("INE000000001", "NSE:BEL", "Bharat Electronics Limited")
FRESH = Quote("NSE:BEL", 2850.0, 1.2, "Bharat Electronics Limited", datetime(2026, 12, 31, 10, 15, tzinfo=IST),
              "fresh")
UNAVAILABLE = Quote("NSE:BEL", None, None, "Bharat Electronics Limited", None, "unavailable")


def _store_account(digits="1234", name="Zerodha"):
    portfolio_store.set_holding(BEL, digits, Decimal("50"), name)


def test_readback_shows_old_and_new_quantity():
    _store_account()
    change = pc.propose("holding", BEL, {"quantity": 60, "account": "1234"}, said="BEL 60 kar do account 1234")
    reply = pc.readback([change], hindi=False)
    assert "50" in reply and "60" in reply
    assert reply.endswith("Save?")


def test_readback_names_company_and_last_four_digits_only():
    _store_account("998877")
    change = pc.propose("holding", BEL, {"quantity": 60, "account": "7766"}, said="BEL 60 account 7766")
    reply = pc.readback([change], hindi=False)
    assert "Bharat Electronics Limited" in reply
    assert "7766" in reply and "998877" not in reply


def test_a_number_the_user_did_not_say_is_refused():
    with pytest.raises(pc.Refused):
        pc.propose("holding", BEL, {"quantity": 10}, said="BEL add karo")


def test_said_450_does_not_allow_45():
    with pytest.raises(pc.Refused):
        pc.propose("levels", BEL, {"sell": 45}, said="BEL ka sell target 450 rakho")


def test_said_45_does_not_allow_450():
    with pytest.raises(pc.Refused):
        pc.propose("levels", BEL, {"sell": 450}, said="BEL ka sell target 45 rakho")


def test_devanagari_and_comma_numbers_are_accepted():
    change = pc.propose("levels", BEL, {"sell": 2850}, said="BEL ka sell target २,८५० rakho")
    assert change.sell == 2850
    change = pc.propose("levels", BEL, {"sell": "2850"}, said="BEL sell 2,850")
    assert change.sell == 2850


def test_account_digits_are_not_a_quantity_unless_said_as_a_number():
    with pytest.raises(pc.Refused):
        pc.propose("holding", BEL, {"quantity": 1234, "account": "1234"}, said="account 1234 mein BEL")
    change = pc.propose("holding", BEL, {"quantity": 1234, "account": "1234"},
                        said="account 1234 mein BEL 1234 share")
    assert change.quantity == Decimal("1234")


def test_account_given_by_the_model_must_be_said_by_the_user():
    _store_account()
    with pytest.raises(pc.Refused):
        pc.propose("holding", BEL, {"quantity": 10, "account": "5678"}, said="BEL 10 share lo")


@pytest.mark.parametrize("value", [True, False, float("nan"), float("inf"), -5, "-5", "5O", ""])
def test_a_bool_nan_infinite_or_negative_value_is_refused(value):
    if value == "":
        change = pc.propose("holding", BEL, {"quantity": value, "buy_price": 2800}, said="BEL 2800 pe")
        assert change.quantity is None
        return
    with pytest.raises(pc.Refused):
        pc.propose("holding", BEL, {"quantity": value}, said="BEL 5 share 5 share")


def test_quantity_with_more_than_four_decimals_is_refused():
    with pytest.raises(pc.Refused):
        pc.propose("holding", BEL, {"quantity": "1.00001"}, said="BEL 1.00001 share")


def test_price_must_be_above_zero():
    with pytest.raises(pc.Refused):
        pc.propose("levels", BEL, {"sell": 0}, said="BEL sell 0")


def test_drop_must_be_between_zero_and_hundred():
    with pytest.raises(pc.Refused):
        pc.propose("watch", BEL, {"drop_percent": 100}, said="BEL 100 percent", quote=FRESH)


def test_refused_carries_an_english_and_a_devanagari_sentence():
    with pytest.raises(pc.Refused) as caught:
        pc.propose("holding", BEL, {"quantity": 10}, said="BEL add karo")
    assert caught.value.reply_en
    assert any("\u0900" <= ch <= "\u097f" for ch in caught.value.reply_hi)


def test_account_is_taken_from_the_only_account():
    _store_account()
    change = pc.propose("holding", BEL, {"quantity": 10}, said="BEL 10 share lo")
    assert change.account == "1234"
    assert change.account_name == "Zerodha"


def test_account_is_left_empty_with_two():
    _store_account("1234", "Zerodha")
    _store_account("5678", "Groww")
    change = pc.propose("holding", BEL, {"quantity": 10}, said="BEL 10 share lo")
    assert change.account == ""


def test_watch_reads_back_reference_time_and_trigger():
    change = pc.propose("watch", BEL, {"drop_percent": 10}, said="BEL 10 percent gir jaye to batao", quote=FRESH)
    reply = pc.readback([change], hindi=False)
    assert change.reference == 2850.0
    assert "2,850" in reply
    assert "10:15" in reply
    assert "2,565" in reply


def test_watch_drop_defaults_to_ten_when_not_said():
    change = pc.propose("watch", BEL, {}, said="BEL watch karo", quote=FRESH)
    assert change.drop == 10


def test_watch_on_unavailable_quote_is_refused():
    with pytest.raises(pc.Refused):
        pc.propose("watch", BEL, {}, said="BEL watch karo", quote=UNAVAILABLE)


def test_watch_without_any_quote_is_refused():
    with pytest.raises(pc.Refused):
        pc.propose("watch", BEL, {}, said="BEL watch karo", quote=None)


def test_hindi_readback_is_devanagari_and_ends_with_save():
    change = pc.propose("levels", BEL, {"sell": 450}, said="BEL ka sell target 450 rakho")
    reply = pc.readback([change], hindi=True)
    assert any("\u0900" <= ch <= "\u097f" for ch in reply)
    assert reply.endswith("Save करूँ?")


def test_propose_writes_nothing():
    _store_account()
    before = portfolio_store.holdings()
    pc.propose("holding", BEL, {"quantity": 60, "account": "1234"}, said="BEL 60 account 1234")
    pc.propose("levels", BEL, {"sell": 450}, said="BEL sell 450")
    pc.propose("watch", BEL, {"drop_percent": 10}, said="BEL 10 percent", quote=FRESH)
    assert portfolio_store.holdings() == before
    assert portfolio_store.levels() == {}
    assert portfolio_store.watches() == {}


def test_apply_writes_all():
    holding = pc.propose("holding", BEL, {"quantity": 50, "account": "1234", "buy_price": 2800},
                         said="account 1234 mein BEL 50 share 2800 pe")
    sell = pc.propose("levels", BEL, {"sell": 450}, said="BEL sell 450")
    watch = pc.propose("watch", BEL, {"drop_percent": 10}, said="BEL 10 percent", quote=FRESH)
    pc.apply([holding])
    pc.apply([sell, watch])
    held = portfolio_store.holdings()
    assert [(h.account, h.quantity) for h in held] == [("1234", Decimal("50"))]
    levels = portfolio_store.levels()["NSE:BEL"]
    assert (levels.buy, levels.sell) == (2800.0, 450.0)
    assert portfolio_store.watches()["NSE:BEL"].reference == 2850.0


def test_apply_refuses_a_holding_with_no_account():
    change = pc.propose("holding", BEL, {"quantity": 10}, said="BEL 10 share lo")
    assert change.account == ""
    with pytest.raises(ValueError):
        pc.apply([change])
    assert portfolio_store.holdings() == []


def test_apply_unwatch_removes_the_watch():
    pc.apply([pc.propose("watch", BEL, {"drop_percent": 10}, said="BEL 10 percent", quote=FRESH)])
    pc.apply([pc.propose("unwatch", BEL, {}, said="BEL ki watch hatao")])
    assert portfolio_store.watches() == {}


def test_command_takes_only_the_whole_sentence():
    assert pc.command("backup portfolio") == "backup"
    assert pc.command("portfolio backup karo") == "backup"
    assert pc.command("restore portfolio") == "restore"
    assert pc.command("portfolio restore karo") == "restore"
    assert pc.command("पोर्टफोलियो बैकअप करो") == "backup"
    assert pc.command("पोर्टफोलियो रिस्टोर करो") == "restore"
    assert pc.command("please backup portfolio now") is None
    assert pc.command("don't restore portfolio") is None
    assert pc.command("portfolio backup karo, BEL 10 share") is None


def test_account_word_then_digits_wins_over_a_number_before_it():
    assert pc.account_from("add 2850 shares to account 1234", {}) == "1234"
    assert pc.account_from("maine 1500 shares account 1234 mein liye", {}) == "1234"


def test_the_other_number_still_counts_when_an_account_is_named():
    change = pc.propose("holding", BEL, {"quantity": 2850, "account": "1234"},
                        said="add 2850 shares to account 1234")
    assert (change.quantity, change.account) == (Decimal("2850"), "1234")
    change = pc.propose("holding", BEL, {"quantity": 1500, "account": "1234"},
                        said="maine 1500 shares account 1234 mein liye")
    assert (change.quantity, change.account) == (Decimal("1500"), "1234")


def test_bare_last_is_not_an_account_word():
    assert pc.account_from("last week maine 1500 kharide", {}) == ""
    change = pc.propose("holding", BEL, {"quantity": 1500}, said="last week maine 1500 kharide")
    assert (change.quantity, change.account) == (Decimal("1500"), "")


def test_digits_then_account_word_only_with_wale_or_nothing_between():
    assert pc.account_from("1234 wale account mein BEL 50", {}) == "1234"
    assert pc.account_from("1234 वाले खाते में BEL 50", {}) == "1234"
    assert pc.account_from("1234 account", {}) == "1234"
    assert pc.account_from("maine 1500 shares account 1234", {}) == "1234"


def test_word_followed_by_digits_wins_over_digits_before_the_word():
    assert pc.account_from("1111 account 2222 mein BEL 50", {}) == "2222"


@pytest.mark.parametrize("hindi, says_no_alerts", [(False, "I'll tell you while Friday and this PC are running"),
                                                   (True, "जब तक Friday और यह PC चालू हैं")])
def test_watch_readback_says_when_it_will_tell_you(hindi, says_no_alerts):
    change = pc.propose("watch", BEL, {"drop_percent": 10}, said="BEL 10 percent gir jaye to batao", quote=FRESH)
    reply = pc.readback([change], hindi=hindi)
    assert says_no_alerts in reply
    assert "alert if" not in reply and "पर अलर्ट।" not in reply and "aren't built" not in reply
    assert "2,565" in reply


def test_the_watch_tool_says_when_it_alerts():
    import portfolio_chat
    text = portfolio_chat.WATCH_TOOL["function"]["description"]
    assert "while Friday and this PC are running" in text
