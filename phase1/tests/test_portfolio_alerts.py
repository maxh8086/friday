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


# --- waiting items: one question, answers, the full text after the close (Task 5) ---

def item(symbol=BEL, kind="drop", price=2500.0, name="Bharat Electronics Limited"):
    return {"kind": kind, "symbol": symbol, "name": name, "price": price, "level": 2565.0,
            "time": "2026-12-31T10:00:00+05:30"}


def test_new_items_wait_unasked_and_one_question_covers_them():
    waiting = alerts.add_waiting([], [item(), item(symbol="NSE:RELIANCE", name="Reliance")])
    now = dt(2026, 12, 31, 10, 0)
    assert [w["asked"] for w in waiting] == [False, False]
    assert alerts.question_due(waiting, now)
    asked = alerts.mark_asked(waiting, now)
    assert all(w["asked"] for w in asked)
    assert not alerts.question_due(asked, dt(2026, 12, 31, 12, 0))     # an unanswered question is not asked again


def test_a_yes_delivers_the_full_text_and_clears_the_waiting_items():
    now = dt(2026, 12, 31, 10, 0)
    waiting = alerts.mark_asked(alerts.add_waiting([], [item()]), now)
    items, left = alerts.deliver(waiting, now, "full")
    assert [i["symbol"] for i in items] == [BEL] and left == []


def test_items_not_yet_asked_are_not_delivered():
    now = dt(2026, 12, 31, 10, 0)
    waiting = alerts.add_waiting([], [item()])
    items, left = alerts.deliver(waiting, now, "full")
    assert items == [] and left == waiting


def test_a_no_leaves_the_items_waiting_for_a_later_ask():
    now = dt(2026, 12, 31, 10, 0)
    waiting = alerts.mark_asked(alerts.add_waiting([], [item()]), now)
    assert [i["symbol"] for i in alerts.pending(waiting)] == [BEL]     # the no changes nothing; "price alerts" finds it


def test_a_short_keeps_the_items_until_after_the_close_that_day():
    now = dt(2026, 12, 31, 11, 0)
    waiting = alerts.mark_asked(alerts.add_waiting([], [item()]), now)
    items, left = alerts.deliver(waiting, now, "short")
    assert items and left[0]["full_after"] == dt(2026, 12, 31, 15, 30).isoformat()
    assert not alerts.question_due(left, dt(2026, 12, 31, 15, 29))
    assert alerts.question_due(left, dt(2026, 12, 31, 15, 30))


@pytest.mark.parametrize("now, full_day", [(dt(2026, 12, 31, 16, 0), (2027, 1, 1)),    # Thursday after the close: Friday
                                           (dt(2027, 1, 1, 16, 0), (2027, 1, 4)),     # Friday after: Monday
                                           (dt(2027, 1, 2, 10, 0), (2027, 1, 4))])    # Saturday: Monday
def test_after_the_close_the_full_text_comes_the_next_trading_day(now, full_day):
    waiting = alerts.mark_asked(alerts.add_waiting([], [item()]), now)
    _, left = alerts.deliver(waiting, now, "short")
    assert left[0]["full_after"] == dt(*full_day, 15, 30).isoformat()


def test_a_full_question_after_a_short_is_asked_once_and_a_no_stops_it():
    now = dt(2026, 12, 31, 11, 0)
    waiting = alerts.mark_asked(alerts.add_waiting([], [item()]), now)
    _, waiting = alerts.deliver(waiting, now, "short")
    later = dt(2026, 12, 31, 15, 30)
    assert alerts.question_due(waiting, later)
    waiting = alerts.mark_asked(waiting, later)
    assert not alerts.question_due(waiting, dt(2026, 12, 31, 16, 0))
    assert [i["symbol"] for i in alerts.pending(waiting)] == [BEL]


def test_the_closing_items_name_only_usable_closed_or_fresh_prices():
    table = {BEL: quote(2850.4, status="closed"), "NSE:X": quote(None, status="unavailable", symbol="NSE:X")}
    found = alerts.closing_items(table, [BEL, "NSE:X"])
    assert [(i["kind"], i["symbol"], i["price"]) for i in found] == [("close", BEL, 2850.4)]


def test_the_close_wording_gives_the_closing_price_in_full_and_no_price_in_short():
    found = [{"kind": "close", "symbol": BEL, "name": "Bharat Electronics Limited", "price": 2850.4, "level": None,
              "time": ""}]
    assert "2850.40" in alerts.full_text(found, hindi=False)
    assert "2850" not in alerts.short_text(found, hindi=False)
    assert "Bharat Electronics Limited" in alerts.short_text(found, hindi=False)


@pytest.mark.parametrize("text, word", [("yes", "yes"), ("haan", "yes"), ("हाँ", "yes"), ("Yes.", "yes"),
                                         ("short", "short"), ("short mein batao", "short"),
                                         ("short में बताओ", "short"), ("silent", "silent"), ("chup", "silent"),
                                         ("no", "no"), ("nahi", "no"), ("नहीं", "no"),
                                         ("what time is it", None), ("yes and tell me about BEL", None)])
def test_the_answer_words_to_the_alert_question(text, word):
    assert alerts.answer_word(text) == word


@pytest.mark.parametrize("text, found", [("price alerts", True), ("alerts batao", True),
                                         ("price alerts बताओ", True), ("अलर्ट बताओ", True),
                                         ("what are the alerts for BEL", False), ("price alerts set karo", False)])
def test_the_price_alerts_command_is_a_whole_sentence(text, found):
    assert alerts.command(text) is found
