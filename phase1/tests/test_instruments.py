"""The securities lists (NSE equities and ETFs): parsing, name matching, and the cached downloads. Tests never use the network."""

import os
import socket
import time
import urllib.error
from datetime import datetime, timedelta, timezone

import pytest

import instruments

REAL_DOWNLOAD = instruments._download   # captured before conftest replaces it with an offline stub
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


# ----- BSE list: companies not on NSE ------------------------------------------------

BSE_HEADER = ("TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,"
              "OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,"
              "ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4")


def _bse_text(*rows):
    """A BSE bhavcopy: the real header and one row per (code, isin, symbol, series, name)."""
    lines = [BSE_HEADER]
    for code, isin, symbol, series, name in rows:
        cells = {column: "" for column in BSE_HEADER.split(",")}
        cells.update(TradDt="2026-12-30", BizDt="2026-12-30", Sgmt="CM", Src="BSE", FinInstrmTp="STK",
                     FinInstrmId=code, ISIN=isin, TckrSymb=symbol, SctySrs=series, FinInstrmNm=name)
        lines.append(",".join(cells[column] for column in BSE_HEADER.split(",")))
    return "\n".join(lines) + "\n"


BSE_TEXT = _bse_text(("500049", "INE263A01024", "BEL", "A", "BHARAT ELECTRONICS LTD."),
                     ("500470", "INE634A01010", "TATASTEEL", "A", "TATA STEEL LTD."),
                     ("12345", "INE000000099", "SHORT", "A", "FIVE DIGIT CODE LTD."),
                     ("A12345", "INE000000098", "ALPHA", "A", "LETTER CODE LTD."),
                     ("1234567", "INE000000097", "LONG", "A", "SEVEN DIGIT LTD."),
                     ("700001", "INE000000096", "DEBT", "F", "DEBENTURE CO LTD."),
                     ("700002", "INE000000095", "GSEC", "G", "GOVERNMENT SECURITY"),
                     ("600001", "", "NOISIN", "A", "NO ISIN LTD."),
                     ("600002", "INE000000094", "NONAME", "A", ""))


def test_parse_bse_keeps_six_digit_equities_with_isin_and_name():
    found = instruments.parse_bse(BSE_TEXT)
    assert [(i.symbol, i.isin, i.name) for i in found] == [
        ("BOM:500049", "INE263A01024", "BHARAT ELECTRONICS LTD."),
        ("BOM:500470", "INE634A01010", "TATA STEEL LTD.")]
    assert not any(i.etf for i in found)


def test_parse_bse_without_its_headers_gives_nothing():
    assert instruments.parse_bse("SYMBOL,NAME OF COMPANY,ISIN NUMBER\nBEL,Bharat Electronics,INE1\n") == []
    assert instruments.parse_bse("") == []


def test_parse_bse_header_without_isin_gives_nothing():
    text = "FinInstrmId,FinInstrmNm,SctySrs\n500049,BHARAT ELECTRONICS LTD.,A\n"
    assert instruments.parse_bse(text) == []


@pytest.fixture
def bse_cache(tmp_path, monkeypatch):
    path = tmp_path / "instruments_bse.csv"
    monkeypatch.setattr(instruments, "BSE_CACHE", path)
    monkeypatch.setattr(instruments, "CACHE", tmp_path / "instruments.csv")
    monkeypatch.setattr(instruments, "ETF_CACHE", tmp_path / "etf_instruments.csv")
    downloads = []
    bodies = {}

    def download(url):
        downloads.append(url)
        if url in bodies:
            return bodies[url]
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)

    monkeypatch.setattr(instruments, "_download", download)
    return path, downloads, bodies


NOW = datetime.now().replace(microsecond=0)   # the real clock only sets dates, never a fixed day


def _bse_url(day):
    return instruments.BSE_URL.format(day=day.strftime("%Y%m%d"))


def test_bse_tries_today_then_earlier_days_until_one_parses(bse_cache):
    path, downloads, bodies = bse_cache
    bodies[_bse_url(NOW - timedelta(days=2))] = BSE_TEXT
    found = instruments.bse_listed(NOW)
    assert [i.symbol for i in found] == ["BOM:500049", "BOM:500470"]
    assert downloads == [_bse_url(NOW), _bse_url(NOW - timedelta(days=1)), _bse_url(NOW - timedelta(days=2))]
    assert path.exists() and "500049" in path.read_text(encoding="utf-8")


def test_bse_offline_stops_at_once_and_keeps_nothing(bse_cache, monkeypatch):
    path, downloads, bodies = bse_cache

    def offline(url):
        downloads.append(url)
        raise urllib.error.URLError("no route to host")

    monkeypatch.setattr(instruments, "_download", offline)
    assert instruments.bse_listed(NOW) == []
    assert len(downloads) == 1 and not path.exists()


def test_bse_timeout_stops_at_once_and_keeps_the_old_copy(bse_cache, monkeypatch):
    path, downloads, bodies = bse_cache
    path.write_text(BSE_TEXT, encoding="utf-8")
    _age(path, OLD)

    def slow(url):
        downloads.append(url)
        raise socket.timeout("timed out")

    monkeypatch.setattr(instruments, "_download", slow)
    assert len(instruments.bse_listed(NOW)) == 2
    assert len(downloads) == 1


def test_bse_empty_file_moves_on_to_the_previous_day(bse_cache, monkeypatch):
    path, downloads, bodies = bse_cache
    bodies[_bse_url(NOW)] = "not a bhavcopy\n"
    bodies[_bse_url(NOW - timedelta(days=1))] = BSE_TEXT
    assert len(instruments.bse_listed(NOW)) == 2
    assert downloads == [_bse_url(NOW), _bse_url(NOW - timedelta(days=1))]


def test_bse_without_now_uses_the_india_date(bse_cache, monkeypatch):
    path, downloads, bodies = bse_cache
    fixed = datetime(2026, 1, 1, 20, 0, tzinfo=timezone.utc)   # 2026-01-02 01:30 in India

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed.astimezone(tz) if tz is not None else fixed.replace(tzinfo=None)

    monkeypatch.setattr(instruments, "datetime", FixedClock)
    bodies["https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_20260102_F_0000.CSV"] = BSE_TEXT
    assert len(instruments.bse_listed()) == 2
    assert downloads == [instruments.BSE_URL.format(day="20260102")]


def test_bse_gives_up_after_eight_days_and_is_empty(bse_cache):
    path, downloads, bodies = bse_cache
    assert instruments.bse_listed(NOW) == []
    assert len(downloads) == 8 and not path.exists()


def test_bse_fresh_cache_is_not_downloaded_again(bse_cache):
    path, downloads, bodies = bse_cache
    path.write_text(BSE_TEXT, encoding="utf-8")
    assert len(instruments.bse_listed(NOW)) == 2
    assert downloads == []


def test_bse_old_cache_is_kept_when_every_download_fails(bse_cache):
    path, downloads, bodies = bse_cache
    path.write_text(BSE_TEXT, encoding="utf-8")
    _age(path, OLD)
    assert len(instruments.bse_listed(NOW)) == 2
    assert len(downloads) == 8 and "500049" in path.read_text(encoding="utf-8")


def test_bse_download_is_capped_at_ten_megabytes(monkeypatch):
    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, size=-1):
            return b"x" * size if size and size > 0 else b"x" * (11 * 1024 * 1024)

    monkeypatch.setattr(instruments.urllib.request, "urlopen", lambda request, timeout=None: Reply())
    with pytest.raises(ValueError):
        REAL_DOWNLOAD("https://example.invalid/file.csv")


def test_bse_size_cap_keeps_the_old_copy(bse_cache, monkeypatch):
    path, downloads, bodies = bse_cache
    path.write_text(BSE_TEXT, encoding="utf-8")
    _age(path, OLD)
    monkeypatch.setattr(instruments, "_download", lambda url: (_ for _ in ()).throw(ValueError("too big")))
    assert len(instruments.bse_listed(NOW)) == 2


def test_exact_matches_are_full_names_or_codes_only():
    items = instruments.parse_bse(BSE_TEXT)
    assert [i.symbol for i in instruments.exact("Bharat Electronics Ltd", items)] == ["BOM:500049"]
    assert [i.symbol for i in instruments.exact("500470", items)] == ["BOM:500470"]
    assert instruments.exact("Bharat", items) == []


# ----- automatic refresh --------------------------------------------------------------

@pytest.fixture
def all_lists(tmp_path, monkeypatch):
    """The three lists at temporary paths; every download goes to a dict of bodies, and any other URL fails."""
    monkeypatch.setattr(instruments, "CACHE", tmp_path / "instruments.csv")
    monkeypatch.setattr(instruments, "ETF_CACHE", tmp_path / "etf_instruments.csv")
    monkeypatch.setattr(instruments, "BSE_CACHE", tmp_path / "instruments_bse.csv")
    monkeypatch.setattr(instruments, "LAST_FORCED", None)
    downloads = []
    bodies = {instruments.LIST_URL: CSV, instruments.ETF_LIST_URL: ETF_CSV, _bse_url(NOW): BSE_TEXT}

    def download(url):
        downloads.append(url)
        if url in bodies:
            return bodies[url]
        raise OSError("offline")

    monkeypatch.setattr(instruments, "_download", download)
    return downloads, bodies


def test_refresh_downloads_all_three_lists_when_missing(all_lists):
    downloads, _ = all_lists
    assert instruments.refresh(NOW) == []
    assert downloads[:2] == [instruments.LIST_URL, instruments.ETF_LIST_URL]
    assert downloads[2] == _bse_url(NOW)
    assert len(instruments.cached()) == 4 and len(instruments.bse_listed(NOW)) == 2


def test_refresh_downloads_nothing_while_every_copy_is_fresh(all_lists):
    downloads, _ = all_lists
    instruments.refresh(NOW)
    downloads.clear()
    assert instruments.refresh(NOW) == [] and downloads == []


def test_refresh_redownloads_only_the_list_that_is_old(all_lists):
    downloads, _ = all_lists
    instruments.refresh(NOW)
    downloads.clear()
    _age(instruments.ETF_CACHE, OLD)
    assert instruments.refresh(NOW) == []
    assert downloads == [instruments.ETF_LIST_URL]


def test_one_failed_list_does_not_stop_the_others(all_lists):
    downloads, bodies = all_lists
    del bodies[instruments.LIST_URL]
    assert instruments.refresh(NOW) == []
    assert instruments.ETF_LIST_URL in downloads and _bse_url(NOW) in downloads
    assert len(instruments.bse_listed(NOW)) == 2


def test_refresh_reports_only_the_error_type_when_a_list_raises(all_lists, monkeypatch):
    downloads, _ = all_lists

    def broken(now=None, force=False):
        raise RuntimeError("Bharat Electronics")

    monkeypatch.setattr(instruments, "bse_listed", broken)
    assert instruments.refresh(NOW) == ["RuntimeError"]
    assert instruments.LIST_URL in downloads and instruments.ETF_LIST_URL in downloads


def test_forced_refresh_downloads_even_fresh_copies(all_lists):
    downloads, _ = all_lists
    instruments.refresh(NOW)
    downloads.clear()
    assert instruments.refresh(NOW, force=True) == []
    assert len(downloads) == 3


def test_force_refresh_runs_at_most_once_in_24_hours(all_lists):
    downloads, _ = all_lists
    assert instruments.force_refresh(NOW) is True
    assert instruments.force_refresh(NOW + timedelta(hours=1)) is False
    assert instruments.force_refresh(NOW + timedelta(hours=23)) is False
    assert instruments.force_refresh(NOW + timedelta(hours=25)) is True
    assert downloads.count(instruments.LIST_URL) == 2   # the two runs that happened, not the throttled ones


def test_force_refresh_throttle_holds_when_the_download_fails(all_lists, monkeypatch):
    downloads, bodies = all_lists
    bodies.clear()
    assert instruments.force_refresh(NOW) is True
    assert instruments.force_refresh(NOW + timedelta(hours=2)) is False
    assert len(downloads) == 3            # equity, ETF, and one BSE try: offline stops at once
