"""Positions, totals and sentences for holdings and levels. Pure arithmetic and text: no sheet, no Drive, no model."""

import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

import portfolio_chat
import portfolio_report
from portfolio_store import Holding, Levels
from quotes import Quote

IST = timezone(timedelta(hours=5, minutes=30))
MOMENT = datetime(2026, 12, 31, 14, 5, tzinfo=IST)
ADVICE_WORDS = re.compile(r"\b(?:recommend\w*|should|buy now|sell now|hold|target|suggest\w*)\b", re.IGNORECASE)
DEVANAGARI = re.compile(r"[\u0900-\u097f]")


def quote(symbol, price, status="fresh", change=1.0, name="Company", at=MOMENT):
    return Quote(symbol=symbol, price=price, change_pct=change, name=name, time=at, status=status)


def holding(account, symbol, quantity, company):
    return Holding(account=account, isin="INE000000001", symbol=symbol, company=company,
                   quantity=Decimal(quantity), as_of="2026-12-31")


def two_stock_case():
    holdings = [holding("1234", "NSE:BEL", "50", "Bharat Electronics Limited"),
                holding("5678", "NSE:BEL", "10", "Bharat Electronics Limited"),
                holding("1234", "NSE:TCS", "10", "Tata Consultancy Services")]
    quotes = {"NSE:BEL": quote("NSE:BEL", 450.0, change=10.0),
              "NSE:TCS": quote("NSE:TCS", 3000.0, change=-2.0)}
    levels = {"NSE:BEL": Levels("NSE:BEL", buy=400.0, sell=450.0),
              "NSE:TCS": Levels("NSE:TCS", buy=2500.0, sell=None)}
    return holdings, quotes, levels


def test_indian_grouping_moved_and_still_importable():
    assert portfolio_report.indian(2850.4) == "2,850.40"
    assert portfolio_report.indian(1234567.5) == "12,34,567.50"
    assert portfolio_chat.indian is portfolio_report.indian


@pytest.mark.parametrize("price, level, kind, state", [
    (449, 450, "sell", "near"),
    (450, 450, "sell", "above"),
    (440, 450, "sell", "below"),
    (305, 300, "buy", "near"),
    (330, 300, "buy", "above"),
    (270, 300, "buy", "below"),
])
def test_position_states(price, level, kind, state):
    assert portfolio_report.position(price, level, kind)[0] == state


def test_position_percent_is_signed_from_the_level():
    assert portfolio_report.position(440, 450, "sell")[1] == pytest.approx(-2.2222, abs=1e-3)
    assert portfolio_report.position(330, 300, "buy")[1] == pytest.approx(10.0)


def test_summary_value_day_change_and_gain():
    holdings, quotes, levels = two_stock_case()
    s = portfolio_report.summary(holdings, quotes, levels)
    assert s.value == pytest.approx(60 * 450 + 10 * 3000)
    expected_change = 60 * 450 * 10 / 110 + 10 * 3000 * -2 / 98
    assert s.day_change == pytest.approx(expected_change)
    assert s.gain == pytest.approx(60 * (450 - 400) + 10 * (3000 - 2500))
    assert (s.priced, s.with_cost, s.total) == (2, 2, 2)
    assert s.unavailable == []
    assert s.accounts == ["1234", "5678"]
    assert s.time == "14:05"


def test_unavailable_stock_is_named_and_not_counted():
    holdings, quotes, levels = two_stock_case()
    quotes["NSE:TCS"] = quote("NSE:TCS", None, status="unavailable")
    s = portfolio_report.summary(holdings, quotes, levels)
    assert s.value == pytest.approx(60 * 450)
    assert s.unavailable == ["Tata Consultancy Services"]
    assert s.total == 2 and s.priced == 1
    text = portfolio_report.summary_text(s, hindi=False)
    assert "Tata Consultancy Services" in text
    assert "left out of the total" in text
    assert "₹0" not in text


def test_all_unavailable_gives_no_total():
    holdings, quotes, levels = two_stock_case()
    quotes = {"NSE:BEL": quote("NSE:BEL", None, status="unavailable"),
              "NSE:TCS": quote("NSE:TCS", None, status="stale")}
    s = portfolio_report.summary(holdings, quotes, levels)
    assert s.priced == 0
    english = portfolio_report.summary_text(s, hindi=False)
    assert "unavailable" in english.lower()
    assert "₹0" not in english and " 0." not in english
    hindi = portfolio_report.summary_text(s, hindi=True)
    assert "उपलब्ध नहीं" in hindi
    assert "₹0" not in hindi


def test_no_buy_price_gives_no_gain():
    holdings, quotes, levels = two_stock_case()
    levels = {}
    s = portfolio_report.summary(holdings, quotes, levels)
    assert s.gain is None
    assert s.with_cost == 0
    assert "gain" not in portfolio_report.summary_text(s, hindi=False).lower()


def test_gain_says_n_of_m_when_not_all_have_a_buy_price():
    holdings, quotes, levels = two_stock_case()
    levels = {"NSE:BEL": Levels("NSE:BEL", buy=400.0, sell=None)}
    s = portfolio_report.summary(holdings, quotes, levels)
    assert s.gain == pytest.approx(60 * 50)
    assert (s.with_cost, s.priced) == (1, 2)
    assert "1 of 2" in portfolio_report.summary_text(s, hindi=False)


def test_summary_english_and_hindi_carry_the_same_numbers():
    holdings, quotes, levels = two_stock_case()
    s = portfolio_report.summary(holdings, quotes, levels)
    english = portfolio_report.summary_text(s, hindi=False)
    hindi = portfolio_report.summary_text(s, hindi=True)
    assert not DEVANAGARI.search(english)
    assert DEVANAGARI.search(hindi)
    numbers = re.findall(r"\d[\d,.:]*\d|\d", english)
    assert numbers
    for number in numbers:
        assert number in hindi


def test_level_text_sell_near_english():
    text = portfolio_report.level_text("BEL", quote("NSE:BEL", 449.0), Levels("NSE:BEL", 400.0, 450.0),
                                       Decimal("50"), hindi=False)
    assert "₹450.00" in text and "₹449.00" in text and "14:05" in text
    assert "sell price" in text and "near" in text


def test_level_text_hindi_has_devanagari_and_the_same_numbers():
    text = portfolio_report.level_text("BEL", quote("NSE:BEL", 449.0), Levels("NSE:BEL", 400.0, 450.0),
                                       Decimal("50"), hindi=True)
    assert DEVANAGARI.search(text)
    assert "₹450.00" in text and "₹449.00" in text and "14:05" in text


def test_level_text_without_levels_or_price():
    assert "No levels" in portfolio_report.level_text("BEL", quote("NSE:BEL", 449.0), None, Decimal("50"), False)
    unavailable = quote("NSE:BEL", None, status="unavailable")
    text = portfolio_report.level_text("BEL", unavailable, Levels("NSE:BEL", 400.0, 450.0), Decimal("50"), False)
    assert "unavailable" in text.lower()
    assert "0.00" not in text


@pytest.mark.parametrize("hindi", [False, True])
def test_sentences_never_advise(hindi):
    holdings, quotes, levels = two_stock_case()
    s = portfolio_report.summary(holdings, quotes, levels)
    texts = [portfolio_report.summary_text(s, hindi),
             portfolio_report.level_text("BEL", quote("NSE:BEL", 449.0), Levels("NSE:BEL", 400.0, 450.0),
                                         Decimal("50"), hindi)]
    for text in texts:
        assert not ADVICE_WORDS.search(text)


def test_summary_table_lists_each_company():
    holdings, quotes, levels = two_stock_case()
    table = portfolio_report.summary_table(holdings, quotes, levels)
    assert "Bharat Electronics Limited" in table
    assert "Tata Consultancy Services" in table
    assert "27,000.00" in table


def test_held_without_levels_still_gives_the_price_line_and_the_shares():
    text = portfolio_report.level_text("BEL", quote("NSE:BEL", 449.0), None, Decimal("50"), False)
    assert "BEL price ₹449.00, as of 14:05." in text
    assert "No levels set for BEL." in text and "You have 50 shares." in text


def test_held_without_levels_hindi_keeps_the_price_line():
    text = portfolio_report.level_text("BEL", quote("NSE:BEL", 449.0), None, Decimal("50"), True)
    assert "₹449.00" in text and "14:05" in text and "कोई स्तर सेट नहीं है" in text and "50 शेयर" in text


def test_no_levels_and_no_shares_gives_only_the_price_line():
    text = portfolio_report.level_text("BEL", quote("NSE:BEL", 449.0), None, Decimal("0"), False)
    assert "BEL price ₹449.00, as of 14:05." in text and "shares" not in text


def test_bse_symbol_without_a_company_name_is_never_its_numeric_code():
    assert portfolio_report._base("BOM:500049") == "BSE-listed company"
    assert portfolio_report._base("NSE:BEL") == "BEL"
