"""The securities list: parsing, name matching, and the cached download. Tests never use the network."""

import os
import time
from datetime import datetime, timedelta

import pytest

import instruments

CSV = ("SYMBOL,NAME OF COMPANY, ISIN NUMBER\n"
       "BEL,Bharat Electronics Limited,INE000000001\n"
       "RELIANCE,Reliance Industries Limited,INE000000002\n"
       "RPOWER,Reliance Power Limited,INE000000003\n")


def test_parse_strips_headers():
    assert instruments.parse(CSV)[0] == instruments.Instrument("INE000000001", "NSE:BEL", "Bharat Electronics Limited")

def test_symbol_wins():
    assert [i.symbol for i in instruments.match("bel", instruments.parse(CSV))] == ["NSE:BEL"]

def test_shared_word_gives_every_candidate():
    assert len(instruments.match("reliance power or industries", instruments.parse(CSV))) >= 2
    assert [i.symbol for i in instruments.match("reliance", instruments.parse(CSV))] == ["NSE:RELIANCE", "NSE:RPOWER"]

def test_unknown_name():
    assert instruments.match("zzz", instruments.parse(CSV)) == []

def test_ampersand_symbol_matches():
    csv = CSV + "M&M,Mahindra & Mahindra Limited,INE000000004\n"
    assert [i.symbol for i in instruments.match("M&M", instruments.parse(csv))] == ["NSE:M&M"]

def test_at_most_three_candidates():
    csv = "SYMBOL,NAME OF COMPANY, ISIN NUMBER\n" + "".join(
        f"X{n},Alpha Company {n} Limited,INE00000001{n}\n" for n in range(6))
    assert len(instruments.match("alpha company", instruments.parse(csv))) == 3


@pytest.fixture
def cache(tmp_path, monkeypatch):
    path = tmp_path / "instruments.csv"
    monkeypatch.setattr(instruments, "CACHE", path)
    downloads = []

    def download(url):
        downloads.append(url)
        return CSV

    monkeypatch.setattr(instruments, "_download", download)
    return path, downloads


def test_download_is_cached(cache):
    path, downloads = cache
    assert [i.symbol for i in instruments.listed()] == ["NSE:BEL", "NSE:RELIANCE", "NSE:RPOWER"]
    assert downloads == [instruments.LIST_URL]
    assert path.exists()

def test_fresh_cache_is_not_downloaded_again(cache):
    path, downloads = cache
    path.write_text(CSV, encoding="utf-8")
    assert len(instruments.listed()) == 3
    assert downloads == []

def test_old_cache_is_refreshed(cache):
    path, downloads = cache
    path.write_text(CSV, encoding="utf-8")
    old = time.time() - 31 * 86400
    os.utime(path, (old, old))
    instruments.listed()
    assert downloads == [instruments.LIST_URL]

def test_failed_refresh_keeps_old_copy(cache, monkeypatch):
    path, _ = cache
    path.write_text(CSV, encoding="utf-8")
    old = time.time() - 31 * 86400
    os.utime(path, (old, old))

    def broken(url):
        raise OSError("no network")

    monkeypatch.setattr(instruments, "_download", broken)
    assert len(instruments.listed()) == 3
    assert path.read_text(encoding="utf-8") == CSV

def test_failed_download_without_cache_is_empty(cache, monkeypatch):
    def broken(url):
        raise OSError("no network")

    monkeypatch.setattr(instruments, "_download", broken)
    assert instruments.listed() == []

def test_refresh_uses_now_argument(cache):
    path, downloads = cache
    path.write_text(CSV, encoding="utf-8")
    later = datetime.fromtimestamp(path.stat().st_mtime) + timedelta(days=31)
    instruments.listed(now=later)
    assert downloads == [instruments.LIST_URL]
