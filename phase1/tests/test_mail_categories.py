"""
Social and Promotions as separate filters, and the counts the new HUD's mail tile shows.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_mail_categories.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import mail   # noqa: E402

PHASE1 = Path(__file__).parent.parent


def test_social_and_promotions_are_separate_and_linkedin_counts_as_social():
    assert mail.query_for("social_only") == "in:inbox {category:social from:linkedin.com}"
    assert mail.query_for("promotions") == "in:inbox category:promotions -from:linkedin.com"
    assert mail.query_for("other") == "in:inbox -category:social -category:promotions -from:linkedin.com"
    assert {"social_only", "promotions", "other"} <= set(mail.FILTERS)


def test_the_old_social_filter_is_unchanged():
    assert mail.query_for("social") == "in:inbox {category:promotions category:social}"


def test_counts_ask_for_ids_only_and_give_total_read_and_unread(monkeypatch):
    seen = []

    def fake_api(url, params=None, **_):
        query = dict(params)["q"]
        seen.append(query)
        size = 2 if query.endswith("is:unread") else 5
        return {"messages": [{"id": f"m{i}"} for i in range(size)]}

    monkeypatch.setattr(mail.google_auth, "api", fake_api)

    rows = mail.counts()

    assert [r["key"] for r in rows] == ["all", "social_only", "promotions", "other"]
    assert rows[0] == {"key": "all", "label": "All", "total": 5, "read": 3, "unread": 2, "capped": False}
    assert len(seen) == 8


def test_server_answers_the_counts_message():
    text = (PHASE1 / "server.py").read_text(encoding="utf-8")

    assert 'kind == "mail_counts"' in text and "def mail_counts_message" in text


def test_new_page_tabs_tile_and_expand_box():
    text = (PHASE1 / "hud" / "next.html").read_text(encoding="utf-8")

    assert 'data-filter="social_only"' in text and 'data-filter="promotions"' in text
    assert 'data-filter="linkedin"' not in text and "Promotions and social" not in text
    assert "case 'mail_counts':" in text and 'id="mail-expand"' in text
