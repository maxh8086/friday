"""Filing PDFs and the local model's classify and summary: no tools, temperature 0, thinking off, and a reply is only
used when it passes the number and advice checks. Made-up companies only. No network; no real model."""

import pytest

import local_chat
import news_feeds
import news_text

FILING = "Example Industries Limited declared a dividend of Rs 2 per share for the year."


def _fake_chat(monkeypatch, content=None, error=None):
    """Replaces local_chat.request. Records each body sent; answers with content, or raises error."""
    sent = []

    def fake(path, body=None, timeout=10):
        sent.append((path, body))
        if error is not None:
            raise error
        return {"choices": [{"message": {"content": content}}]}
    monkeypatch.setattr(local_chat, "request", fake)
    return sent


def test_classify_unknown_word_is_evening(monkeypatch):
    _fake_chat(monkeypatch, content="maybe later")
    assert news_text.classify(FILING, "local-model") == "evening"


def test_classify_known_word_is_used(monkeypatch):
    _fake_chat(monkeypatch, content="now")
    assert news_text.classify(FILING, "local-model") == "now"


def test_classify_model_down_is_evening(monkeypatch):
    _fake_chat(monkeypatch, error=local_chat.LocalError("llama-server isn't running."))
    assert news_text.classify(FILING, "local-model") == "evening"


def test_summary_with_invented_number_is_dropped(monkeypatch):
    _fake_chat(monkeypatch, content="Example Industries Limited declared a dividend of Rs 7 per share.")
    assert news_text.summarise(FILING, "local-model") == ""


def test_summary_with_advice_is_dropped(monkeypatch):
    _fake_chat(monkeypatch, content="Example Industries Limited declared a dividend of Rs 2. You should buy.")
    assert news_text.summarise(FILING, "local-model") == ""


def test_summary_that_keeps_the_facts_is_used(monkeypatch):
    _fake_chat(monkeypatch, content="Example Industries Limited declared a dividend of Rs 2 per share.")
    assert news_text.summarise(FILING, "local-model") == "Example Industries Limited declared a dividend of Rs 2 per share."


def test_no_tools_in_request(monkeypatch):
    sent = _fake_chat(monkeypatch, content="now")
    news_text.classify(FILING, "local-model")
    monkeypatch.setattr(local_chat, "request", lambda path, body=None, timeout=10: (
        sent.append((path, body)) or {"choices": [{"message": {"content": "Example Industries Limited declared a dividend of Rs 2 per share."}}]}))
    news_text.summarise(FILING, "local-model")
    assert len(sent) == 2
    for path, body in sent:
        assert path == "/v1/chat/completions"
        assert "tools" not in body and "tool_choice" not in body
        assert body["temperature"] == 0
        assert body["chat_template_kwargs"] == {"enable_thinking": False}
        assert body["stream"] is False


def test_pdf_other_host_not_fetched():
    fetched = []

    def fetch(url, limit):
        fetched.append(url)
        return b"%PDF-1.4"

    assert news_text.pdf_text("https://example.com/filing.pdf", fetch=fetch) == ""
    assert news_text.pdf_text("http://nsearchives.nseindia.com/filing.pdf", fetch=fetch) == ""
    assert fetched == []


def test_pdf_garbage_is_empty():
    def fetch(url, limit):
        return b"<html>Not a PDF</html>"

    url = "https://nsearchives.nseindia.com/corporate/EXAMPLE_x.pdf"
    assert news_text.pdf_text(url, fetch=fetch) == ""


def test_pdf_feed_error_is_empty():
    def fetch(url, limit):
        raise news_feeds.FeedError("too large")

    assert news_text.pdf_text("https://nsearchives.nseindia.com/corporate/EXAMPLE_x.pdf", fetch=fetch) == ""
