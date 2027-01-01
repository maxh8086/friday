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


# Filing PDFs: pdfplumber reads the text layer, pypdfium2 renders scans, docTR reads them. Every library is a fake here.

import io
import sys
import types

import numpy as np

URL = "https://nsearchives.nseindia.com/corporate/EXAMPLE_x.pdf"
PDF = b"%PDF-1.4 fake"


def _fetch(data=PDF):
    return lambda url, limit: data


class _Page:
    def __init__(self, text):
        self._text = text

    def extract_text(self):
        return self._text


class _Doc:
    def __init__(self, pages, encryption=None):
        self.pages = pages
        self.doc = types.SimpleNamespace(encryption=encryption)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_pdfplumber(monkeypatch, pages, encryption=None):
    module = types.ModuleType("pdfplumber")
    module.open = lambda stream: _Doc([_Page(text) for text in pages], encryption)
    monkeypatch.setitem(sys.modules, "pdfplumber", module)


def _no_ocr(monkeypatch):
    monkeypatch.setattr(news_text, "_render", lambda data: pytest.fail("OCR must not run"))
    monkeypatch.setattr(news_text, "_recognise", lambda images: pytest.fail("OCR must not run"))


def test_text_layer_is_read_and_whitespace_collapsed(monkeypatch):
    _fake_pdfplumber(monkeypatch, ["Example   Industries\n Limited", "dividend Rs 2"])
    _no_ocr(monkeypatch)
    assert news_text.pdf_text(URL, fetch=_fetch()) == "Example Industries Limited dividend Rs 2"


def test_only_the_first_ten_pages_are_read(monkeypatch):
    _fake_pdfplumber(monkeypatch, [f"page{i}" for i in range(1, 13)])
    _no_ocr(monkeypatch)
    text = news_text.pdf_text(URL, fetch=_fetch())
    assert "page10" in text and "page11" not in text


def test_text_is_capped_at_8000_characters(monkeypatch):
    _fake_pdfplumber(monkeypatch, ["word " * 5000])
    _no_ocr(monkeypatch)
    assert len(news_text.pdf_text(URL, fetch=_fetch())) == 8000


def test_encrypted_pdf_is_empty_without_ocr(monkeypatch):
    _fake_pdfplumber(monkeypatch, ["secret"], encryption=("R", "O"))
    _no_ocr(monkeypatch)
    assert news_text.pdf_text(URL, fetch=_fetch()) == ""


def test_missing_pdfplumber_is_empty(monkeypatch):
    monkeypatch.setitem(sys.modules, "pdfplumber", None)
    assert news_text.pdf_text(URL, fetch=_fetch()) == ""


def test_scan_is_ocr_read_with_prefix(monkeypatch):
    _fake_pdfplumber(monkeypatch, ["", "  "])
    monkeypatch.setattr(news_text, "_render", lambda data: ["page-image-1", "page-image-2"])
    monkeypatch.setattr(news_text, "_recognise", lambda images: "Example  dividend Rs 2")
    assert news_text.pdf_text(URL, fetch=_fetch()) == "[scanned, OCR] Example dividend Rs 2"


def test_ocr_text_with_prefix_stays_within_8000(monkeypatch):
    _fake_pdfplumber(monkeypatch, [""])
    monkeypatch.setattr(news_text, "_render", lambda data: ["image"])
    monkeypatch.setattr(news_text, "_recognise", lambda images: "word " * 5000)
    text = news_text.pdf_text(URL, fetch=_fetch())
    assert text.startswith(news_text.OCR_PREFIX) and len(text) <= 8000


def test_ocr_failure_is_empty(monkeypatch):
    _fake_pdfplumber(monkeypatch, [""])
    monkeypatch.setattr(news_text, "_render", lambda data: ["image"])

    def broken(images):
        raise RuntimeError("model download failed")
    monkeypatch.setattr(news_text, "_recognise", broken)
    assert news_text.pdf_text(URL, fetch=_fetch()) == ""


def test_render_takes_five_pages_at_about_200_dpi(monkeypatch):
    rendered = []

    class _Bitmap:
        def to_pil(self):
            return self

        def convert(self, mode):
            return f"rgb-{mode}"

    class _Page:
        def __init__(self, index):
            self.index = index

        def render(self, scale):
            rendered.append((self.index, round(scale * 72)))
            return _Bitmap()

    class _PdfDocument:
        def __init__(self, data):
            self.pages = [_Page(i) for i in range(9)]

        def __len__(self):
            return len(self.pages)

        def __getitem__(self, index):
            return self.pages[index]

        def close(self):
            pass

    module = types.ModuleType("pypdfium2")
    module.PdfDocument = _PdfDocument
    monkeypatch.setitem(sys.modules, "pypdfium2", module)
    images = news_text._render(PDF)
    assert images == ["rgb-RGB"] * 5
    assert [index for index, _ in rendered] == [0, 1, 2, 3, 4]
    assert all(dpi == 200 for _, dpi in rendered)


def test_predictor_is_built_once_and_lazily(monkeypatch):
    built = []
    models = types.ModuleType("doctr.models")

    def ocr_predictor(pretrained):
        built.append(pretrained)
        return lambda images: types.SimpleNamespace(render=lambda: f"read {len(images)} pages")
    models.ocr_predictor = ocr_predictor
    doctr = types.ModuleType("doctr")
    doctr.models = models
    monkeypatch.setitem(sys.modules, "doctr", doctr)
    monkeypatch.setitem(sys.modules, "doctr.models", models)
    monkeypatch.setattr(news_text, "_PREDICTOR", [])
    assert built == []
    assert news_text._recognise([np.zeros((4, 4, 3), dtype=np.uint8)]) == "read 1 pages"
    assert news_text._recognise([np.zeros((4, 4, 3), dtype=np.uint8)]) == "read 1 pages"
    assert built == [True]
