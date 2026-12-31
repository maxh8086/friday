"""Price alert rules: the targets, when a level is crossed, when a check is due, and the wording. No model, no network."""

from datetime import datetime, timedelta, timezone

import pytest

import portfolio_alerts as alerts
import portfolio_store
import quotes

IST = timezone(timedelta(hours=5, minutes=30))
BEL = "NSE:BEL"


def dt(year, month, day, hour, minute, second=0):
    return datetime(year, month, day, hour, minute, second, tzinfo=IST)


def quote(price, status="fresh", symbol=BEL, when=None):
    return quotes.Quote(symbol, price, None, "Bharat Electronics Limited",
                        when or dt(2026, 12, 30, 12, 0), status)


DROP = alerts.Target(key="NSE:BEL|drop|2565.0000", symbol=BEL, kind="drop", level=2565.0)
SELL = alerts.Target(key="NSE:BEL|sell|450.0000", symbol=BEL, kind="sell", level=450.0)


# --- targets ---

def test_a_drop_watch_becomes_a_level_below_its_reference():
    watch = portfolio_store.Watch(BEL, 2850.0, "09:30", 10.0)
    found = alerts.targets({BEL: watch}, {})
    assert len(found) == 1
    assert found[0].kind == "drop"
    assert found[0].level == pytest.approx(2565.0)
    assert found[0].key == "NSE:BEL|drop|2565.0000"


def test_a_sell_level_is_a_target_and_a_missing_one_is_not():
    levels = {BEL: portfolio_store.Levels(BEL, None, 450.0), "NSE:TCS": portfolio_store.Levels("NSE:TCS", 3000.0, None)}
    found = alerts.targets({}, levels)
    assert [(t.kind, t.symbol, t.level) for t in found] == [("sell", BEL, 450.0)]


def test_a_removed_watch_has_no_target():
    assert alerts.targets({}, {}) == []


# --- crossing ---

def test_a_drop_fires_at_the_level_and_not_just_above_it():
    items, fired = alerts.evaluate([DROP], {BEL: quote(2565.00)}, set(), False)
    assert [i["kind"] for i in items] == ["drop"]
    assert items[0]["symbol"] == BEL and items[0]["price"] == 2565.0 and items[0]["level"] == 2565.0
    items, fired = alerts.evaluate([DROP], {BEL: quote(2565.05)}, set(), False)
    assert items == [] and fired == set()


def test_a_sell_fires_at_or_above_the_level():
    items, _ = alerts.evaluate([SELL], {BEL: quote(450.0)}, set(), False)
    assert [i["kind"] for i in items] == ["sell"]


def test_a_second_check_on_the_same_side_fires_nothing():
    items, fired = alerts.evaluate([DROP], {BEL: quote(2560.0)}, set(), False)
    assert len(items) == 1
    items, fired = alerts.evaluate([DROP], {BEL: quote(2550.0)}, fired, False)
    assert items == [] and fired == {DROP.key}


def test_going_back_across_and_over_again_fires_once_more():
    _, fired = alerts.evaluate([DROP], {BEL: quote(2560.0)}, set(), False)
    _, fired = alerts.evaluate([DROP], {BEL: quote(2600.0)}, fired, False)
    assert fired == set()
    items, fired = alerts.evaluate([DROP], {BEL: quote(2560.0)}, fired, False)
    assert len(items) == 1 and fired == {DROP.key}


@pytest.mark.parametrize("status, price", [("stale", 2500.0), ("unavailable", None)])
def test_a_stale_or_missing_quote_never_fires_and_leaves_the_state(status, price):
    items, fired = alerts.evaluate([DROP], {BEL: quote(price, status)}, set(), False)
    assert items == [] and fired == set()
    items, fired = alerts.evaluate([DROP], {BEL: quote(price, status)}, {DROP.key}, False)
    assert items == [] and fired == {DROP.key}


def test_a_closed_quote_counts_only_when_allowed():
    items, _ = alerts.evaluate([DROP], {BEL: quote(2500.0, "closed")}, set(), False)
    assert items == []
    items, _ = alerts.evaluate([DROP], {BEL: quote(2500.0, "closed")}, set(), True)
    assert len(items) == 1


def test_a_removed_watch_drops_its_key():
    _, fired = alerts.evaluate([], {}, {DROP.key}, False)
    assert fired == set()


def test_a_changed_level_is_a_new_armed_key():
    changed = alerts.Target(key="NSE:BEL|drop|2400.0000", symbol=BEL, kind="drop", level=2400.0)
    items, fired = alerts.evaluate([changed], {BEL: quote(2390.0)}, {DROP.key}, False)
    assert [i["level"] for i in items] == [2400.0]
    assert fired == {changed.key}


# --- when a check is due ---

def test_a_check_is_due_only_in_market_hours_on_a_weekday():
    assert alerts.due(dt(2026, 12, 30, 9, 15), None) is True
    assert alerts.due(dt(2026, 12, 30, 9, 14), None) is False
    assert alerts.due(dt(2027, 1, 2, 11, 0), None) is False        # Saturday


def test_a_check_waits_300_seconds_after_the_last_one():
    last = dt(2026, 12, 30, 10, 0)
    assert alerts.due(last + timedelta(seconds=299), last) is False
    assert alerts.due(last + timedelta(seconds=300), last) is True


def test_the_closing_line_is_once_after_1530_on_a_trading_day():
    assert alerts.closing_due(dt(2026, 12, 30, 15, 31), "", True) is True
    assert alerts.closing_due(dt(2026, 12, 30, 15, 30), "", True) is False
    assert alerts.closing_due(dt(2026, 12, 30, 15, 31), "2026-12-30", True) is False
    assert alerts.closing_due(dt(2026, 12, 30, 15, 31), "", False) is False     # a holiday
    assert alerts.closing_due(dt(2027, 1, 2, 15, 31), "", True) is False        # Saturday


# --- wording ---

def test_the_short_text_names_the_company_and_not_the_price():
    items = [{"kind": "drop", "symbol": BEL, "name": "Bharat Electronics Limited", "price": 2560.0,
              "level": 2565.0, "time": "2026-12-30T12:00:00+05:30"}]
    short = alerts.short_text(items, False)
    assert "Bharat Electronics Limited" in short
    assert "2560" not in short and "2565" not in short


def test_the_full_text_gives_the_price_and_the_level():
    items = [{"kind": "sell", "symbol": BEL, "name": "Bharat Electronics Limited", "price": 451.0,
              "level": 450.0, "time": "2026-12-30T12:00:00+05:30"}]
    full = alerts.full_text(items, False)
    assert "Bharat Electronics Limited" in full and "451" in full and "450" in full


def test_hindi_wording_is_devanagari():
    items = [{"kind": "drop", "symbol": BEL, "name": "Bharat Electronics Limited", "price": 2560.0,
              "level": 2565.0, "time": "2026-12-30T12:00:00+05:30"}]
    assert any("\u0900" <= ch <= "\u097f" for ch in alerts.full_text(items, True))
    assert any("\u0900" <= ch <= "\u097f" for ch in alerts.short_text(items, True))
    assert any("\u0900" <= ch <= "\u097f" for ch in alerts.ASK[1])
    assert any("\u0900" <= ch <= "\u097f" for ch in alerts.UNAVAILABLE[1])
