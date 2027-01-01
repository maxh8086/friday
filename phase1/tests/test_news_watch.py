"""One poll of the company feeds, the evening, morning and weekly summaries, and their wording. Made-up companies only
(Example Industries Limited, NSE:EXAMPLE, BOM:599999). Every feed, PDF and model call is a fake; nothing is saved."""

from datetime import datetime, timedelta, timezone

import pytest

import news_feeds
import news_store
import news_watch
from news_feeds import FeedError, Item
from news_rules import Company

IST = timezone(timedelta(hours=5, minutes=30))
EXAMPLE = Company("NSE:EXAMPLE", "Example Industries Limited")
PDF_LINK = "https://nsearchives.nseindia.com/corporate/EXAMPLE_01012027073415_Filing.pdf"


def _state():
    return {"seen": {}, "items": [], "done": {"evening": "", "morning": "", "weekly": ""}, "failed": {},
            "told_failed": ""}


def _item(text="Dividend of Rs 2 per share for the year", category="Dividend", link=PDF_LINK,
          at="2027-01-05T10:00:00+05:30", company="Example Industries Limited", scrip="EXAMPLE", source="nse"):
    return Item(source, company, scrip, category, text, link, at)


def _reader(feeds, calls=None):
    """read(source) from a dict of feed -> items, or a FeedError to raise."""
    def read(source):
        if calls is not None:
            calls.append(source)
        value = feeds.get(source, [])
        if isinstance(value, Exception):
            raise value
        return value
    return read


def _no_pdf(url):
    return ""


def _poll(feeds, moment, state, companies=(EXAMPLE,), calls=None, pdf=_no_pdf, classify=None, summarise=None):
    return news_watch.poll(list(companies), moment, "local-model", state, read=_reader(feeds, calls), pdf=pdf,
                           classify=classify or (lambda text, model: "evening"),
                           summarise=summarise or (lambda text, model: ""))


def test_no_companies_means_no_request():
    calls = []
    assert _poll({"nse": [_item()]}, datetime(2027, 1, 5, 10, 0, tzinfo=IST), _state(), companies=(), calls=calls) == []
    assert calls == []


def test_same_filing_told_once():
    state = _state()
    moment = datetime(2027, 1, 5, 10, 0, tzinfo=IST)
    first = _poll({"nse": [_item()]}, moment, state)
    second = _poll({"nse": [_item()]}, moment + timedelta(minutes=10), state)
    assert len(first) == 1
    assert second == []
    assert first[0]["kind"] == "news" and first[0]["symbol"] == "NSE:EXAMPLE"
    assert first[0]["line"].startswith("Example Industries Limited: Dividend. Dividend of Rs 2 per share")
    assert first[0]["line"].endswith("(NSE, 10:00)")


def test_skip_level_is_not_stored():
    state = _state()
    waiting = _poll({"nse": [_item(category="Trading Window", text="Trading window closed")]},
                    datetime(2027, 1, 5, 10, 0, tzinfo=IST), state)
    assert waiting == []
    assert state["seen"] == {}
    assert state["items"] == []


def test_downgrade_starts_with_warning():
    item = _item(category="Credit Rating- Revision", text="CRISIL has downgraded the rating to BBB+ with stable outlook")
    [waiting] = _poll({"nse": [item]}, datetime(2027, 1, 5, 10, 0, tzinfo=IST), _state())
    assert "WARNING, rating downgrade. CRISIL has downgraded" in waiting["line"]


def test_direction_unavailable():
    item = _item(category="Credit Rating- New", text="Rating assigned to the new bank facility")
    [waiting] = _poll({"nse": [item]}, datetime(2027, 1, 5, 10, 0, tzinfo=IST), _state(),
                      pdf=lambda url: "")
    assert "Rating direction unavailable. " in waiting["line"]
    assert waiting["unclear"] is True
    assert waiting["filing"] == ""


def test_failed_feed_is_named_not_no_news():
    state = _state()
    moment = datetime(2027, 1, 5, 18, 31, tzinfo=IST)
    waiting = _poll({"nse": FeedError("cut off")}, moment, state)
    assert waiting == []
    assert "nse" in state["failed"]
    summary = news_watch.summary("evening", moment, state, False)
    assert summary is not None
    assert "NSE couldn't be read since 18:31." in summary["line"]


def test_evening_once_after_1830():
    state = _state()
    state["done"]["evening"] = "2027-01-04"
    assert "evening" not in news_watch.due(datetime(2027, 1, 5, 18, 0, tzinfo=IST), state)
    moment = datetime(2027, 1, 5, 18, 31, tzinfo=IST)
    assert "evening" in news_watch.due(moment, state)
    assert news_watch.summary("evening", moment, state, False) is None
    assert state["done"]["evening"] == "2027-01-05"
    assert "evening" not in news_watch.due(datetime(2027, 1, 5, 18, 40, tzinfo=IST), state)


def test_missed_summary_given_at_next_start():
    state = _state()
    state["done"]["evening"] = "2027-01-04"
    state["items"].append({"symbol": "NSE:EXAMPLE", "name": "Example Industries Limited", "source": "nse",
                           "category": "Dividend", "level": "now",
                           "line": "Example Industries Limited: Dividend. Dividend of Rs 2 per share (NSE, 10:00).",
                           "link": PDF_LINK, "at": "2027-01-05T10:00:00+05:30"})
    moment = datetime(2027, 1, 6, 9, 0, tzinfo=IST)
    assert "evening" in news_watch.due(moment, state)
    summary = news_watch.summary("evening", moment, state, False)
    assert summary is not None
    assert "Dividend of Rs 2 per share" in summary["line"]
    assert "evening" not in news_watch.due(moment, state)


def test_weekly_saturday():
    state = _state()
    state["done"]["weekly"] = "2027-01-02"
    state["items"].append({"symbol": "NSE:EXAMPLE", "name": "Example Industries Limited", "source": "nse",
                           "category": "Dividend", "level": "now",
                           "line": "Example Industries Limited: Dividend. Dividend of Rs 2 per share (NSE, 10:00).",
                           "link": PDF_LINK, "at": "2027-01-04T10:00:00+05:30"})
    assert "weekly" not in news_watch.due(datetime(2027, 1, 8, 12, 0, tzinfo=IST), state)
    saturday = datetime(2027, 1, 9, 8, 30, tzinfo=IST)
    assert "weekly" in news_watch.due(saturday, state)
    summary = news_watch.summary("weekly", saturday, state, False)
    assert summary is not None and "Dividend of Rs 2 per share" in summary["line"]


def test_repeats_grouped():
    state = _state()
    first = _item(text="Dividend of Rs 2 per share for the year", link=PDF_LINK)
    second = _item(text="Dividend of Rs 3 per share for the quarter",
                   link="https://nsearchives.nseindia.com/corporate/EXAMPLE_02012027073415_Filing.pdf")
    moment = datetime(2027, 1, 5, 10, 0, tzinfo=IST)
    assert len(_poll({"nse": [first, second]}, moment, state)) == 2
    summary = news_watch.summary("evening", datetime(2027, 1, 5, 18, 31, tzinfo=IST), state, False)
    assert summary["line"].count("Example Industries Limited: Dividend.") == 1
    assert "(2 filings)" in summary["line"]
    assert set(summary["links"]) == {first.link, second.link}


def test_hindi_lead_in_is_devanagari():
    state = _state()
    state["items"].append({"symbol": "NSE:EXAMPLE", "name": "Example Industries Limited", "source": "nse",
                           "category": "Dividend", "level": "now",
                           "line": "Example Industries Limited: Dividend. Dividend of Rs 2 (NSE, 10:00).",
                           "link": PDF_LINK, "at": "2027-01-05T10:00:00+05:30"})
    summary = news_watch.summary("evening", datetime(2027, 1, 5, 18, 31, tzinfo=IST), state, True)
    lead = summary["line"].split(" Example Industries Limited")[0]
    assert any("\u0900" <= char <= "\u097f" for char in lead)
    assert "Dividend of Rs 2" in summary["line"]


def test_evening_window_runs_from_previous_cutoff_to_this_cutoff():
    state = _state()
    state["items"].append({"symbol": "NSE:EXAMPLE", "name": "Example Industries Limited", "source": "nse",
                           "category": "Dividend", "level": "now",
                           "line": "Example Industries Limited: Dividend. Late filing (NSE, 19:00).",
                           "link": PDF_LINK, "at": "2027-01-04T19:00:00+05:30"})
    state["items"].append({"symbol": "NSE:EXAMPLE", "name": "Example Industries Limited", "source": "nse",
                           "category": "Dividend", "level": "now",
                           "line": "Example Industries Limited: Dividend. After cut-off (NSE, 19:00).",
                           "link": PDF_LINK, "at": "2027-01-05T19:00:00+05:30"})
    summary = news_watch.summary("evening", datetime(2027, 1, 5, 18, 31, tzinfo=IST), state, False)
    assert "Late filing" in summary["line"]
    assert "After cut-off" not in summary["line"]
    later = news_watch.summary("evening", datetime(2027, 1, 6, 18, 31, tzinfo=IST), state, False)
    assert "After cut-off" in later["line"]


def test_morning_window_is_yesterday_midnight_to_this_morning():
    state = _state()
    state["items"].append({"symbol": "NSE:EXAMPLE", "name": "Example Industries Limited", "source": "nse",
                           "category": "Dividend", "level": "now",
                           "line": "Example Industries Limited: Dividend. Morning item (NSE, 10:00).",
                           "link": PDF_LINK, "at": "2027-01-04T10:00:00+05:30"})
    summary = news_watch.summary("morning", datetime(2027, 1, 5, 8, 1, tzinfo=IST), state, False)
    assert summary is not None and "Morning item" in summary["line"]


def test_et_message_uses_the_evening_window():
    state = _state()
    state["items"].append({"symbol": "NSE:EXAMPLE", "name": "Example Industries Limited", "source": "et",
                           "category": "", "level": "news",
                           "line": "Example Industries Limited: News. Order win (Economic Times, 19:00).",
                           "link": "https://economictimes.indiatimes.com/example.cms",
                           "at": "2027-01-04T19:00:00+05:30"})
    message = news_watch.et_message(datetime(2027, 1, 5, 18, 31, tzinfo=IST), state)
    assert "Order win" in message
    assert "https://economictimes.indiatimes.com/example.cms" in message


def test_informed_exchange_line_is_bare_and_summarised():
    item = _item(text="Example Industries Limited has informed the Exchange about Dividend", category="Dividend",
                 link=PDF_LINK)
    [waiting] = _poll({"nse": [item]}, datetime(2027, 1, 5, 10, 0, tzinfo=IST), _state(),
                      pdf=lambda url: "Filing text", summarise=lambda text, model: "Summary of the filing.")
    assert "Summary of the filing." in waiting["line"]
    assert waiting["unclear"] is False


OCR = "[scanned, OCR] "


def test_summary_from_ocr_is_marked_and_the_prefix_is_not_spoken():
    seen = []

    def summarise(text, model):
        seen.append(text)
        return "Example Industries Limited declared a dividend of Rs 2 per share."
    item = _item(text="Example Industries Limited has informed the Exchange about Dividend", category="Dividend")
    [waiting] = _poll({"nse": [item]}, datetime(2027, 1, 5, 10, 0, tzinfo=IST), _state(),
                      pdf=lambda url: OCR + "Example dividend Rs 2", summarise=summarise)
    assert seen == ["Example dividend Rs 2"]
    assert " (scanned, read by OCR) (NSE, " in waiting["line"]
    assert "OCR]" not in waiting["line"] and "[scanned" not in waiting["line"]


def test_text_layer_summary_is_not_marked():
    item = _item(text="Example Industries Limited has informed the Exchange about Dividend", category="Dividend")
    [waiting] = _poll({"nse": [item]}, datetime(2027, 1, 5, 10, 0, tzinfo=IST), _state(),
                      pdf=lambda url: "Filing text", summarise=lambda text, model: "Summary of the filing.")
    assert "scanned" not in waiting["line"]


def test_rating_direction_from_ocr_is_marked_and_the_prefix_is_not_spoken():
    item = _item(text="Credit Rating assigned to the bank facilities", category="Credit Rating", link=PDF_LINK)
    [waiting] = _poll({"nse": [item]}, datetime(2027, 1, 5, 10, 0, tzinfo=IST), _state(),
                      pdf=lambda url: OCR + "the rating has been upgraded to AA-")
    assert "Rating upgrade. " in waiting["line"]
    assert "(scanned, read by OCR) (NSE, 10:00)" in waiting["line"]
    assert "OCR]" not in waiting["line"]
