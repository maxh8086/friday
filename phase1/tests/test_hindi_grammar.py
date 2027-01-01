"""Grammar of three Hindi replies: Friday speaks of herself in the feminine, and plurals agree."""

from pathlib import Path

import kb_summaries

SERVER = (Path(__file__).resolve().parent.parent / "server.py").read_text(encoding="utf-8")


def test_friday_is_feminine_when_she_asks_to_turn_cleanup_on():
    assert "हटा या आर्काइव कर सकती है" in SERVER
    assert "कर सकता है" not in SERVER


def test_one_sender_and_several_senders_agree():
    assert "'भेजने वाले' if senders == 1 else 'भेजने वालों'" in SERVER


def test_the_summary_says_most_mails_came_in_the_plural():
    data = {"days": 7, "since": "2027-01-01", "complete": True, "before": None, "asked": [],
            "meetings": {"count": 0, "with": []},
            "mail": {"received": 3, "read": 1, "trash": 1, "archive": 1, "top": [],
                     "by_category": {"promotions": {"received": 3}}}}
    said = kb_summaries.text(data, hindi=True)
    assert "सबसे ज़्यादा मेल promotions में आए (3)।" in said
