import json

import pytest, google_auth, google_fakes

def test_create_uses_india_time(monkeypatch):
    fake = google_fakes.install(monkeypatch); google_fakes.connect()
    fake.route(google_auth.SHEETS_URL, lambda m, u, h, b: google_fakes.json_reply({"spreadsheetId": "abc_1"}))
    assert google_auth.sheet_create("Friday quotes") == "abc_1"
    assert b"Asia/Kolkata" in fake.calls[-1][3]

def test_create_recalculates_every_minute(monkeypatch):
    fake = google_fakes.install(monkeypatch); google_fakes.connect()
    fake.route(google_auth.SHEETS_URL, lambda m, u, h, b: google_fakes.json_reply({"spreadsheetId": "abc_1"}))
    google_auth.sheet_create("Friday quotes")
    assert json.loads(fake.calls[-1][3])["properties"]["autoRecalc"] == "MINUTE"

@pytest.mark.parametrize("symbol", ["=IMPORTXML(1)", "BEL", "NSE:BEL\"", ""])
def test_write_refuses_anything_but_a_symbol(monkeypatch, symbol):
    fake = google_fakes.install(monkeypatch); google_fakes.connect()
    with pytest.raises(google_auth.GoogleError):
        google_auth.sheet_write("abc_1", [[symbol]])
    assert not [c for c in fake.calls if c[1].startswith(google_auth.SHEETS_URL)]

def test_write_accepts_ampersand(monkeypatch):
    fake = google_fakes.install(monkeypatch); google_fakes.connect()
    fake.route(google_auth.SHEETS_URL, lambda m, u, h, b: google_fakes.json_reply({}))
    google_auth.sheet_write("abc_1", [["NSE:M&M"]])
    assert b"GOOGLEFINANCE" in fake.calls[-1][3]

def test_write_put_range_matches_body_range(monkeypatch):
    import json
    from urllib.parse import urlsplit, parse_qs
    fake = google_fakes.install(monkeypatch); google_fakes.connect()
    fake.route(google_auth.SHEETS_URL, lambda m, u, h, b: google_fakes.json_reply({}))
    google_auth.sheet_write("abc_1", [["NSE:BEL"], ["NSE:M&M"], ["BOM:500325"]])
    method, url, _headers, body = fake.calls[-1]
    assert method == "PUT"
    url_range = urlsplit(url).path.rsplit("/values/", 1)[1]
    assert url_range == json.loads(body)["range"] == "A2:E4"
    assert parse_qs(urlsplit(url).query)["valueInputOption"] == ["USER_ENTERED"]

def test_read_refuses_bad_sheet_id(monkeypatch):
    google_fakes.install(monkeypatch); google_fakes.connect()
    with pytest.raises(google_auth.GoogleError):
        google_auth.sheet_read("../x", 2)

def test_sign_in_without_scopes_cannot_use_sheets(monkeypatch):
    google_fakes.connect(scopes=False)
    assert not google_auth.can_use_sheets()
