"""The securities lists (NSE equities and ETFs): parsing, name matching, and the cached downloads. Tests never use the network."""

import os
import time
from datetime import datetime, timedelta

import pytest

import instruments

CSV = ("SYMBOL,NAME OF COMPANY, ISIN NUMBER\n"
       "BEL,Bharat Electronics Limited,INE000000001\n"
       "RELIANCE,Reliance Industries Limited,INE000000002\n"
       "RPOWER,Reliance Power Limited,INE000000003\n")
ETF_CSV = ("Symbol,Underlying Asset,SecurityName,DateofListing,MarketLot,ISINNumber,FaceValue,ETF Underlying,Underlying Key\n"
           "LIQUIDBEES,Government Securities,NIPINDETFLIQUIDBEES,16-Jul-03,1,INF732E01037,1000,DEBT,Overnight ETFs and Liquid ETF\n")
OLD = 31 * 86400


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

def test_etf_rows_parse_with_etf_header():
    assert instruments.parse(ETF_CSV) == [
        instruments.Instrument("INF732E01037", "NSE:LIQUIDBEES", "NIPINDETFLIQUIDBEES", True)]

def test_equity_rows_are_not_etfs():
    assert not instruments.parse(CSV)[0].etf

def test_both_header_styles_in_one_parse_call_each():
    assert len(instruments.parse(CSV)) == 3 and len(instruments.parse(ETF_CSV)) == 1

def test_spaced_spoken_symbol_matches():
    items = instruments.parse(ETF_CSV)
    assert [i.symbol for i in instruments.match("liquid bees", items)] == ["NSE:LIQUIDBEES"]


@pytest.fixture
def cache(tmp_path, monkeypatch):
    equity_path = tmp_path / "instruments.csv"
    etf_path = tmp_path / "etf_instruments.csv"
    monkeypatch.setattr(instruments, "CACHE", equity_path)
    monkeypatch.setattr(instruments, "ETF_CACHE", etf_path)
    downloads = []
    bodies = {instruments.LIST_URL: CSV, instruments.ETF_LIST_URL: ETF_CSV}

    def download(url):
        downloads.append(url)
        return bodies[url]

    monkeypatch.setattr(instruments, "_download", download)
    return equity_path, etf_path, downloads


def _age(path, seconds):
    stamp = time.time() - seconds
    os.utime(path, (stamp, stamp))


def test_download_is_cached(cache):
    equity_path, etf_path, downloads = cache
    found = instruments.listed()
    assert [i.symbol for i in found] == ["NSE:BEL", "NSE:RELIANCE", "NSE:RPOWER", "NSE:LIQUIDBEES"]
    assert downloads == [instruments.LIST_URL, instruments.ETF_LIST_URL]
    assert equity_path.exists() and etf_path.exists()

def test_etfs_are_flagged(cache):
    assert [i.etf for i in instruments.listed()] == [False, False, False, True]

def test_fresh_caches_are_not_downloaded_again(cache):
    equity_path, etf_path, downloads = cache
    equity_path.write_text(CSV, encoding="utf-8")
    etf_path.write_text(ETF_CSV, encoding="utf-8")
    assert len(instruments.listed()) == 4
    assert downloads == []

def test_old_caches_are_refreshed(cache):
    equity_path, etf_path, downloads = cache
    equity_path.write_text(CSV, encoding="utf-8")
    etf_path.write_text(ETF_CSV, encoding="utf-8")
    _age(equity_path, OLD)
    _age(etf_path, OLD)
    instruments.listed()
    assert downloads == [instruments.LIST_URL, instruments.ETF_LIST_URL]

def test_failed_refresh_keeps_old_copies(cache, monkeypatch):
    equity_path, etf_path, _ = cache
    equity_path.write_text(CSV, encoding="utf-8")
    etf_path.write_text(ETF_CSV, encoding="utf-8")
    _age(equity_path, OLD)
    _age(etf_path, OLD)

    def broken(url):
        raise OSError("no network")

    monkeypatch.setattr(instruments, "_download", broken)
    assert len(instruments.listed()) == 4
    assert equity_path.read_text(encoding="utf-8") == CSV
    assert etf_path.read_text(encoding="utf-8") == ETF_CSV

def test_failed_etf_download_does_not_block_equities(cache, monkeypatch):
    equity_path, etf_path, _ = cache
    etf_path.write_text(ETF_CSV, encoding="utf-8")
    _age(etf_path, OLD)
    bodies = {instruments.LIST_URL: CSV}

    def download(url):
        if url not in bodies:
            raise OSError("no network")
        return bodies[url]

    monkeypatch.setattr(instruments, "_download", download)
    found = instruments.listed()
    assert [i.symbol for i in found] == ["NSE:BEL", "NSE:RELIANCE", "NSE:RPOWER", "NSE:LIQUIDBEES"]
    assert equity_path.read_text(encoding="utf-8") == CSV

def test_failed_download_without_cache_is_empty(cache, monkeypatch):
    def broken(url):
        raise OSError("no network")

    monkeypatch.setattr(instruments, "_download", broken)
    assert instruments.listed() == []

def test_refresh_uses_now_argument(cache):
    equity_path, etf_path, downloads = cache
    equity_path.write_text(CSV, encoding="utf-8")
    etf_path.write_text(ETF_CSV, encoding="utf-8")
    later = datetime.fromtimestamp(equity_path.stat().st_mtime) + timedelta(days=31)
    instruments.listed(now=later)
    assert downloads == [instruments.LIST_URL, instruments.ETF_LIST_URL]


def test_cached_reads_the_disk_copies_only(cache):
    equity_path, etf_path, downloads = cache
    assert instruments.cached() == []                      # no copy yet: nothing, and no download
    equity_path.write_text(CSV, encoding="utf-8")
    etf_path.write_text(ETF_CSV, encoding="utf-8")
    found = instruments.cached()
    assert [item.symbol for item in found] == ["NSE:BEL", "NSE:RELIANCE", "NSE:RPOWER", "NSE:LIQUIDBEES"]
    assert downloads == []


def test_cached_keeps_an_old_copy_and_never_downloads(cache):
    equity_path, etf_path, downloads = cache
    equity_path.write_text(CSV, encoding="utf-8")
    _age(equity_path, OLD)
    assert len(instruments.cached()) == 3
    assert downloads == []


def test_normal_words_join_and_shorten_company_words():
    assert instruments.normal_words("Mahindra & Mahindra Financial Services Limited") == [
        "mahindra", "and", "mahindra", "financial", "services"]
    assert instruments.normal_words("Alpha Company Limited") == ["alpha", "co"]
    assert instruments.normal_words("Beta Corporation Ltd") == ["beta", "corp"]
    assert instruments.normal_words("Gamma Corpn") == ["gamma", "corp"]
    assert instruments.normal_words("Share Price ka Bhav") == []


def test_full_name_with_and_picks_the_one_company_alone():
    csv = CSV + ("M&M,Mahindra & Mahindra Limited,INE000000004\n"
                 "MMFSL,Mahindra & Mahindra Financial Services Limited,INE000000005\n")
    assert [i.symbol for i in instruments.match("Mahindra and Mahindra", instruments.parse(csv))] == ["NSE:M&M"]
