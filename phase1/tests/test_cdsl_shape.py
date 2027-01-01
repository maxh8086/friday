"""The CDSL shape spike: masking, skeleton and describe never keep a real letter or digit, and main writes a file and
prints no mail text. Tests use a faked Gmail and a temporary folder; nothing reaches the network or the data folder."""

import base64
import sys
from pathlib import Path

import pytest

SPIKES = Path(__file__).resolve().parent.parent / "spikes"
sys.path.insert(0, str(SPIKES))

import cdsl_shape   # noqa: E402
import google_auth  # noqa: E402
import mail         # noqa: E402


def _b64(text):
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def test_mask_keeps_only_layout_words_and_punctuation():
    assert cdsl_shape.mask("Sr. No. 12 Company: Alpha Co Limited\tISIN IN9876543210") \
        == "Sr. No. 99 Company: xxxxx xx xxxxxxx\tISIN xx9999999999"


def test_mask_leaves_no_original_letter_or_digit_in_invented_text():
    original = "Bharat Electronics Limited ISIN INE000000001 Account 1234567890 नाम 42 mail@example.com"
    masked = cdsl_shape.mask(original)
    assert masked.isascii()
    assert "Bharat" not in masked and "INE" not in masked and "1234" not in masked and "example" not in masked
    assert not any(ch.isdigit() and ch != "9" for ch in masked)
    assert "ISIN" in masked and "Account" in masked
    assert masked.endswith("xxx 99 " + "x" * 12 + ".xxx")   # mail@example.com: @ is not a stay character


def test_skeleton_drops_attributes_comments_script_and_head():
    markup = ('<html><head><title>Secret</title><style>p{color:red}</style></head>'
              '<body class="x" onload="y"><!-- hidden 123 --><script>var a=1;</script>'
              '<table border="1"><tr><td>Name: Alpha 12</td></tr></table><weird-tag>No 5</weird-tag></body></html>')
    skeleton = cdsl_shape.skeleton(markup)
    assert skeleton == "<html><body><table><tr><td>Name: xxxxx 99</td></tr></table><tag>No 9</tag></body></html>"
    for leaked in ("Secret", "color", "onload", "border", "hidden", "var", "class"):
        assert leaked not in skeleton


def test_skeleton_decodes_entities_before_masking():
    assert cdsl_shape.skeleton("<p>Alpha &amp; 7</p>") == "<p>xxxxx & 9</p>"


def _part(mime, body_text=None, filename=None, size=None, attachment=False, headers=None):
    part = {"mimeType": mime, "headers": headers or []}
    body = {}
    if body_text is not None:
        body["data"] = _b64(body_text)
        body["size"] = len(body_text)
    if size is not None:
        body["size"] = size
    if attachment:
        body["attachmentId"] = "att-secret-id"
    part["body"] = body
    if filename is not None:
        part["filename"] = filename
    return part


def test_describe_masks_text_and_skeletons_html_and_never_decodes_attachments(monkeypatch):
    def no_fetch(*args, **kwargs):
        raise AssertionError("describe must not fetch anything")
    monkeypatch.setattr(google_auth, "api", no_fetch)
    payload = {"mimeType": "multipart/mixed", "parts": [
        _part("text/plain", "Holding 1234 units"),
        _part("text/html", '<p class="a">Alpha 7</p><script>x()</script>'),
        _part("application/pdf", filename="Statement Alpha 2024.pdf", size=4096, attachment=True),
        _part("application/x-evil;name=run", filename="invoice.exe", size=10, attachment=True),
    ]}
    text = cdsl_shape.describe(payload)
    assert "multipart/mixed" in text
    assert "xxxxxxx 9999 xxxxx" in text
    assert "<p>xxxxx 9</p>" in text
    assert "application/pdf" in text and "4096" in text
    assert "xxxxxxxxx xxxxx 9999.pdf" in text
    assert "other" in text                      # the bad mime type is not written as it is
    assert "att-secret-id" not in text
    assert "Statement" not in text and "Alpha" not in text and "2024" not in text
    assert "invoice" not in text and ".exe" not in text
    assert "Holding" not in text and "units" not in text and "script" not in text


def test_describe_writes_no_headers(monkeypatch):
    monkeypatch.setattr(google_auth, "api", lambda *a, **k: pytest.fail("no fetch"))
    payload = {"mimeType": "text/plain", "headers": [{"name": "Subject", "value": "Secret subject"}],
               "body": {"data": _b64("hello"), "size": 5}}
    text = cdsl_shape.describe(payload)
    assert "Subject" not in text and "Secret" not in text


def _message(sender, subject):
    return {"id": "x", "payload": {"mimeType": "text/plain", "headers": [
        {"name": "From", "value": sender}, {"name": "Subject", "value": subject}],
        "body": {"data": _b64("Name: Alpha Co 12"), "size": 16}}}


def test_main_skips_a_wrong_sender_writes_the_file_and_prints_no_mail_text(monkeypatch, tmp_path, capsys):
    calls = []
    right = _message("CDSL <services@cdslindia.co.in>", "Transactions In Your Demat Account")
    wrong = _message("Spam <spam@example.com>", "Transactions In Your Demat Account")

    def fake_api(url, params=None, timeout=None):
        calls.append((url, tuple(params or ())))
        if url == mail.LIST_URL:
            return {"messages": [{"id": "m1"}, {"id": "m2"}]}
        if url.endswith("/m1"):
            return wrong
        if url.endswith("/m2"):
            return right
        raise AssertionError(f"unexpected fetch {url}")
    monkeypatch.setattr(google_auth, "api", fake_api)
    monkeypatch.setattr(cdsl_shape.tempfile, "gettempdir", lambda: str(tmp_path))

    assert cdsl_shape.main([]) == 0

    listing = [params for url, params in calls if url == mail.LIST_URL][0]
    assert ("q", 'from:services@cdslindia.co.in subject:"Transactions In Your Demat Account" newer_than:1y') in listing
    assert ("maxResults", "3") in listing
    written = (tmp_path / "cdsl_shape.txt").read_text(encoding="utf-8")
    assert "xxxx" in written and "Alpha" not in written
    out = capsys.readouterr().out
    assert str(tmp_path / "cdsl_shape.txt") in out
    assert "1 mail" in out
    assert "Alpha" not in out and "Name" not in out and "spam" not in out


def test_main_with_no_mail_says_so_and_writes_nothing(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(google_auth, "api", lambda url, params=None, timeout=None: {"messages": []})
    monkeypatch.setattr(cdsl_shape.tempfile, "gettempdir", lambda: str(tmp_path))
    cdsl_shape.main([])
    assert not (tmp_path / "cdsl_shape.txt").exists()
    assert "No" in capsys.readouterr().out


def test_main_prints_only_the_exception_type_name(monkeypatch, capsys):
    def broken(url, params=None, timeout=None):
        raise KeyError("Alpha 12")
    monkeypatch.setattr(google_auth, "api", broken)
    cdsl_shape.main([])
    out = capsys.readouterr().out
    assert "KeyError" in out and "Alpha" not in out
