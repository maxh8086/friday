"""Matching a spoken name to a confirmed company, and the word normalising it uses. The securities lists are gone (the
quote sheet looks up new symbols), so these tests check that nothing downloads or caches a list any more."""

import pytest

import instruments
from instruments import Instrument

BEL = Instrument("INE000000001", "NSE:BEL", "Bharat Electronics Limited")
RELIANCE = Instrument("INE000000002", "NSE:RELIANCE", "Reliance Industries Limited")
RPOWER = Instrument("INE000000003", "NSE:RPOWER", "Reliance Power Limited")
LIQUID = Instrument("INE732E01037", "NSE:LIQUIDBEES", "Nippon India ETF Liquid BeES", etf=True)
MM = Instrument("", "NSE:M&M", "Mahindra & Mahindra Limited")
MMFSL = Instrument("", "NSE:MMFSL", "Mahindra & Mahindra Financial Services Limited")


def test_symbol_wins():
    assert [i.symbol for i in instruments.match("bel", [BEL, RELIANCE])] == ["NSE:BEL"]


def test_shared_word_gives_every_candidate():
    assert [i.symbol for i in instruments.match("reliance", [RELIANCE, RPOWER, BEL])] == ["NSE:RELIANCE", "NSE:RPOWER"]
    assert len(instruments.match("reliance power or industries", [RELIANCE, RPOWER, BEL])) >= 2


def test_unknown_name():
    assert instruments.match("zzz", [BEL, RELIANCE]) == []


def test_ampersand_symbol_matches():
    assert [i.symbol for i in instruments.match("M&M", [MM, MMFSL])] == ["NSE:M&M"]


def test_at_most_three_candidates():
    items = [Instrument("", f"NSE:ALPHA{n}", f"Alpha Company {n} Limited") for n in range(1, 5)]
    assert len(instruments.match("alpha company", items)) == 3


def test_spaced_spoken_symbol_matches():
    assert [i.symbol for i in instruments.match("liquid bees", [LIQUID, BEL])] == ["NSE:LIQUIDBEES"]


def test_etf_flag_defaults_to_false_for_equities():
    assert BEL.etf is False and LIQUID.etf is True


def test_normal_words_join_and_shorten_company_words():
    assert instruments.normal_words("Mahindra & Mahindra Financial Services Limited") == [
        "mahindra", "and", "mahindra", "financial", "services"]
    assert instruments.normal_words("Alpha Company Limited") == ["alpha", "co"]
    assert instruments.normal_words("Beta Corporation Ltd") == ["beta", "corp"]
    assert instruments.normal_words("Gamma Corpn") == ["gamma", "corp"]
    assert instruments.normal_words("Share Price ka Bhav") == []


def test_full_name_with_and_picks_the_one_company_alone():
    assert [i.symbol for i in instruments.match("Mahindra and Mahindra", [MM, MMFSL])] == ["NSE:M&M"]


@pytest.mark.parametrize("name", ["listed", "cached", "refresh", "force_refresh", "bse_listed", "parse", "parse_bse",
                                  "exact", "_download", "CACHE", "BSE_CACHE", "LIST_URL", "BSE_URL"])
def test_no_securities_list_is_downloaded_or_cached(name):
    assert not hasattr(instruments, name)
