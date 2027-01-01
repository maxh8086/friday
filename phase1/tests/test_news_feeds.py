"""The company announcement feeds: the allowed hosts, the four feed formats, and the refusals that must never read as
"no news". Samples are made up (Example Industries Limited, EXAMPLE, 599999). Tests never use the network."""

import pytest

import news_feeds
from news_feeds import FeedError

NSE_SAMPLE = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>NSE</title>
<item>
<title>Example Industries Limited</title>
<link>https://nsearchives.nseindia.com/corporate/EXAMPLE_01012027073415_Filing.pdf</link>
<description>
 Outcome of the board meeting &amp; results |SUBJECT: General Updates
</description>
<pubDate>01-Jan-2027 07:34:15</pubDate>
</item>
</channel></rss>"""

ACTIONS_SAMPLE = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>NSE corporate actions</title>
<item>
<title>Example Industries Limited - Ex-Date: 08-Jan-2027</title>
<link>https://nsearchives.nseindia.com/corporate/EXAMPLE_action.pdf</link>
<description>PURPOSE: Final Dividend - Rs 2 Per Share, Record Date: 09-Jan-2027</description>
<pubDate>01-Jan-2027 09:00:00</pubDate>
</item>
</channel></rss>"""

BSE_SAMPLE = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>BSE</title>
<item>
<title>Example Industries Limited (599999)</title>
<scripcode>599999</scripcode>
<link>https://www.bseindia.com/xml-data/corpfiling/AttachLive/example.pdf</link>
<description>Credit Rating- Revision</description>
<pubDate>01-Jan-2027 06:17:30</pubDate>
</item>
</channel></rss>"""

ET_SAMPLE = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>ET</title>
<item>
<title><![CDATA[Example Industries Limited shares rise after order win]]></title>
<link>https://economictimes.indiatimes.com/markets/stocks/news/example.cms</link>
<description><![CDATA[Example Industries Limited said it won a new order worth Rs 40 crore.]]></description>
<pubDate>Fri, 01 Jan 2027 10:30:00 +0530</pubDate>
</item>
</channel></rss>"""

EMPTY_SAMPLE = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>NSE</title></channel></rss>"""


def test_parse_nse_item():
    [item] = news_feeds.parse("nse", NSE_SAMPLE)
    assert item.source == "nse"
    assert item.company == "Example Industries Limited"
    assert item.scrip == "EXAMPLE"
    assert item.category == "General Updates"
    assert item.text == "Outcome of the board meeting & results"
    assert item.link == "https://nsearchives.nseindia.com/corporate/EXAMPLE_01012027073415_Filing.pdf"
    assert item.at == "2027-01-01T07:34:15+05:30"


def test_parse_actions():
    [item] = news_feeds.parse("nse_actions", ACTIONS_SAMPLE)
    assert item.source == "nse_actions"
    assert item.company == "Example Industries Limited"
    assert item.category == "Corporate action"
    assert item.text == "PURPOSE: Final Dividend - Rs 2 Per Share, Record Date: 09-Jan-2027"


def test_parse_bse_scrip():
    [item] = news_feeds.parse("bse", BSE_SAMPLE)
    assert item.company == "Example Industries Limited"
    assert item.scrip == "599999"
    assert item.category == ""
    assert item.text == "Credit Rating- Revision"
    assert item.at == "2027-01-01T06:17:30+05:30"


def test_parse_et_cdata():
    [item] = news_feeds.parse("et", ET_SAMPLE)
    assert item.company == ""
    assert "Example Industries Limited shares rise after order win" in item.text
    assert "new order worth Rs 40 crore" in item.text
    assert item.at == "2027-01-01T10:30:00+05:30"


def test_html_page_is_feed_error():
    page = b"<html><head><title>Access Denied</title></head><body>Blocked</body></html>"
    with pytest.raises(FeedError):
        news_feeds.parse("nse", page)


def test_doctype_is_refused():
    data = b'<!DOCTYPE rss [<!ENTITY x "y">]><rss version="2.0"><channel></channel></rss>'
    with pytest.raises(FeedError):
        news_feeds.parse("nse", data)


def test_cut_off_xml_is_feed_error():
    with pytest.raises(FeedError):
        news_feeds.parse("nse", NSE_SAMPLE[: len(NSE_SAMPLE) // 2])


def test_download_refuses_other_host_and_http():
    with pytest.raises(FeedError):
        news_feeds.download("https://example.com/feed.xml", 1000)
    with pytest.raises(FeedError):
        news_feeds.download("http://nsearchives.nseindia.com/content/RSS/Online_announcements.xml", 1000)
    assert news_feeds.allowed(news_feeds.URLS["nse"])
    assert not news_feeds.allowed("https://evil.example.net/" + "nsearchives.nseindia.com")


def test_empty_channel_is_empty_list():
    assert news_feeds.parse("nse", EMPTY_SAMPLE) == []


def test_read_passes_the_feed_url_and_limit():
    seen = []

    def fake(url, limit):
        seen.append((url, limit))
        return EMPTY_SAMPLE

    assert news_feeds.read("nse_actions", fetch=fake) == []
    assert seen == [(news_feeds.URLS["nse_actions"], 10_000_000)]
