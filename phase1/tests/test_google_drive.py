"""Friday's Drive calls for the portfolio backup: drive_find, drive_create, drive_update and drive_read.
Every call goes to a FakeGoogle; no test reaches Google."""

import json
from urllib.parse import parse_qs, urlsplit

import pytest

import google_auth
import google_fakes

NAME = "Friday portfolio backup.json"
DRIVE_OFF = ("The Google Drive API is off in your Cloud project. Enable it in Google Cloud Console, then try again.")


def _parts(body):
    """The JSON metadata and the media of a multipart upload body (the boundary is the first line)."""
    boundary = body.split(b"\r\n", 1)[0]
    pieces = [p for p in body.split(boundary)[1:] if p.strip() not in (b"", b"--", b"--\r\n")]
    metadata = json.loads(pieces[0].split(b"\r\n\r\n", 1)[1].strip())
    media = json.loads(pieces[1].split(b"\r\n\r\n", 1)[1].strip())
    return metadata, media


def test_create_sends_name_and_revision(monkeypatch):
    fake = google_fakes.install(monkeypatch)
    google_fakes.connect()
    fake.route(google_auth.DRIVE_UPLOAD_URL, lambda m, u, h, b: google_fakes.json_reply({"id": "new_1"}))
    assert google_auth.drive_create(NAME, {"holdings": []}, 3) == "new_1"
    method, url, _headers, body = fake.calls[-1]
    assert method == "POST"
    assert parse_qs(urlsplit(url).query)["uploadType"] == ["multipart"]
    metadata, media = _parts(body)
    assert metadata["name"] == NAME
    assert metadata["mimeType"] == "application/json"
    assert metadata["appProperties"] == {"revision": "3"}
    assert media == {"holdings": []}


def test_find_escapes_the_name_and_skips_trash(monkeypatch):
    fake = google_fakes.install(monkeypatch)
    google_fakes.connect()
    fake.route(google_auth.DRIVE_URL, lambda m, u, h, b: google_fakes.json_reply({"files": []}))
    assert google_auth.drive_find("it's a 'test'\\name") is None
    query = parse_qs(urlsplit(fake.calls[-1][1]).query)["q"][0]
    assert query == "name = 'it\\'s a \\'test\\'\\\\name' and trashed = false"


def test_find_returns_the_highest_revision(monkeypatch):
    fake = google_fakes.install(monkeypatch)
    google_fakes.connect()
    files = {"files": [{"id": "old", "appProperties": {"revision": "2"}},
                       {"id": "new", "appProperties": {"revision": "5"}}]}
    fake.route(google_auth.DRIVE_URL, lambda m, u, h, b: google_fakes.json_reply(files))
    assert google_auth.drive_find(NAME) == {"id": "new", "revision": 5}


@pytest.mark.parametrize("file_id", ["../x", "a/b", "", "id?alt=media", "x y"])
def test_bad_file_id_is_refused_before_any_call(monkeypatch, file_id):
    fake = google_fakes.install(monkeypatch)
    google_fakes.connect()
    with pytest.raises(google_auth.GoogleError):
        google_auth.drive_read(file_id)
    with pytest.raises(google_auth.GoogleError):
        google_auth.drive_update(file_id, {}, 1)
    assert fake.calls == []


def test_drive_off_says_so(monkeypatch):
    fake = google_fakes.install(monkeypatch)
    google_fakes.connect()
    reason = {"error": {"errors": [{"reason": "accessNotConfigured"}]}}
    fake.route(google_auth.DRIVE_URL, lambda m, u, h, b: google_fakes.json_reply(reason, status=403))
    with pytest.raises(google_auth.GoogleError) as caught:
        google_auth.drive_find(NAME)
    assert str(caught.value) == DRIVE_OFF
    assert len([c for c in fake.calls if c[1].startswith(google_auth.DRIVE_URL)]) == 1


def test_drive_needs_the_file_permission(monkeypatch):
    fake = google_fakes.install(monkeypatch)
    google_fakes.connect(scopes=False)
    with pytest.raises(google_auth.NotConnected):
        google_auth.drive_find(NAME)
    assert fake.calls == []


def test_update_is_a_patch_to_the_file(monkeypatch):
    fake = google_fakes.install(monkeypatch)
    google_fakes.connect()
    fake.route(google_auth.DRIVE_UPLOAD_URL, lambda m, u, h, b: google_fakes.json_reply({"id": "f1"}))
    google_auth.drive_update("f1", {"holdings": [1]}, 4)
    method, url, _headers, body = fake.calls[-1]
    assert method == "PATCH"
    assert urlsplit(url).path == "/upload/drive/v3/files/f1"
    metadata, media = _parts(body)
    assert metadata["appProperties"] == {"revision": "4"}
    assert media == {"holdings": [1]}


def test_read_returns_the_stored_object(monkeypatch):
    fake = google_fakes.install(monkeypatch)
    google_fakes.connect()
    fake.route(google_auth.DRIVE_URL, lambda m, u, h, b: google_fakes.json_reply({"revision": 2, "holdings": []}))
    assert google_auth.drive_read("f1") == {"revision": 2, "holdings": []}
    assert urlsplit(fake.calls[-1][1]).path == "/drive/v3/files/f1"
    assert parse_qs(urlsplit(fake.calls[-1][1]).query)["alt"] == ["media"]


def test_read_refuses_a_reply_that_is_not_an_object(monkeypatch):
    fake = google_fakes.install(monkeypatch)
    google_fakes.connect()
    fake.route(google_auth.DRIVE_URL, lambda m, u, h, b: (200, b"[1, 2]"))
    with pytest.raises(google_auth.GoogleError):
        google_auth.drive_read("f1")
