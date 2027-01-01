"""The protected portfolio store: confirmed companies, accounts, holdings, levels, watches and the quote sheet's id.
Tests never use the network or DPAPI outside this Windows user's own temporary files."""

from decimal import Decimal

import pytest

import google_auth
import portfolio_store
from instruments import Instrument

BEL = Instrument("INE000000001", "NSE:BEL", "Bharat Electronics Limited")


def test_confirm_is_kept_and_encrypted():
    portfolio_store.confirm(Instrument("INE000000001", "NSE:BEL", "Bharat Electronics Limited"))
    assert [i.symbol for i in portfolio_store.known()] == ["NSE:BEL"]
    assert b"BEL" not in portfolio_store.FILE.read_bytes()


def test_etf_flag_is_saved_and_restored():
    portfolio_store.confirm(Instrument("INE000000009", "NSE:LIQUIDBEES", "Nippon India ETF Liquid BeES", etf=True))
    restored = portfolio_store.known()
    assert restored == [Instrument("INE000000009", "NSE:LIQUIDBEES", "Nippon India ETF Liquid BeES", etf=True)]
    assert restored[0].etf is True


def test_damaged_file_is_an_error_and_is_not_overwritten():
    portfolio_store.FILE.parent.mkdir(parents=True, exist_ok=True)
    portfolio_store.FILE.write_bytes(b"junk")
    with pytest.raises(portfolio_store.StoreError):
        portfolio_store.load()
    assert portfolio_store.FILE.read_bytes() == b"junk"


def test_damaged_file_is_not_overwritten_by_confirm():
    portfolio_store.FILE.parent.mkdir(parents=True, exist_ok=True)
    portfolio_store.FILE.write_bytes(b"junk")
    with pytest.raises(portfolio_store.StoreError):
        portfolio_store.confirm(Instrument("INE000000001", "NSE:BEL", "Bharat Electronics Limited"))
    assert portfolio_store.FILE.read_bytes() == b"junk"


def test_missing_file_loads_as_empty():
    assert portfolio_store.load() == {
        "version": 2, "sheet_id": "", "instruments": {}, "accounts": {}, "holdings": [], "levels": {},
        "watches": {}, "follows": {"mails": [], "companies": {}}, "revision": 0, "backup_revision": 0,
    }
    assert portfolio_store.known() == []


def test_sheet_is_created_once(monkeypatch):
    calls = []
    monkeypatch.setattr(google_auth, "sheet_create", lambda title: calls.append(title) or "abc_1")
    assert portfolio_store.sheet_id() == portfolio_store.sheet_id() == "abc_1"
    assert calls == ["Friday quotes"]


# --- stage 2: accounts, holdings, levels, watches, revision, backup ---

def _write_file(data):
    """Saves a raw store dict through the real encryption, so a test can start from an older shape."""
    portfolio_store.FILE.parent.mkdir(parents=True, exist_ok=True)
    portfolio_store.save(data)


def test_a_version_1_file_loads_with_no_holdings():
    _write_file({"version": 1, "sheet_id": "s", "instruments": {}})
    assert portfolio_store.holdings() == []
    assert portfolio_store.levels() == {}
    assert portfolio_store.revision() == 0


def test_same_account_and_isin_is_corrected_not_added():
    portfolio_store.set_holding(BEL, "1234", Decimal("50"))
    portfolio_store.set_holding(BEL, "1234", Decimal("12.5"))
    holdings = portfolio_store.holdings()
    assert len(holdings) == 1
    assert holdings[0].quantity == Decimal("12.5")
    assert holdings[0].account == "1234"
    assert holdings[0].isin == "INE000000001"
    assert holdings[0].symbol == "NSE:BEL"
    assert holdings[0].company == "Bharat Electronics Limited"


def test_two_accounts_hold_the_same_company():
    portfolio_store.set_holding(BEL, "1234", Decimal("50"))
    portfolio_store.set_holding(BEL, "5678", Decimal("10"), account_name="Zerodha")
    assert sorted(h.account for h in portfolio_store.holdings()) == ["1234", "5678"]
    assert portfolio_store.accounts() == {"5678": "Zerodha"}


def test_quantity_zero_removes():
    portfolio_store.set_holding(BEL, "1234", Decimal("50"))
    portfolio_store.set_holding(BEL, "1234", Decimal("0"))
    assert portfolio_store.holdings() == []


def test_set_levels_keeps_the_other_level():
    portfolio_store.set_levels(BEL, None, 450.0)
    portfolio_store.set_levels(BEL, 300.0, None)
    assert portfolio_store.levels() == {"NSE:BEL": portfolio_store.Levels("NSE:BEL", 300.0, 450.0)}


def test_set_watch_and_unwatch():
    portfolio_store.set_watch(BEL, 400.0, "09:30", 2.0)
    watch = portfolio_store.watches()["NSE:BEL"]
    assert watch == portfolio_store.Watch("NSE:BEL", 400.0, "09:30", 2.0, "armed")
    assert portfolio_store.unwatch("NSE:BEL") is True
    assert portfolio_store.watches() == {}
    assert portfolio_store.unwatch("NSE:BEL") is False


def test_every_change_raises_the_revision():
    assert portfolio_store.revision() == 0
    portfolio_store.confirm(BEL)
    after_confirm = portfolio_store.revision()
    assert after_confirm == 1
    portfolio_store.set_holding(BEL, "1234", Decimal("50"))
    assert portfolio_store.revision() == after_confirm + 1
    before = portfolio_store.revision()
    portfolio_store.set_levels(BEL, None, 450.0)
    assert portfolio_store.revision() == before + 1
    before = portfolio_store.revision()
    portfolio_store.set_watch(BEL, 400.0, "09:30", 2.0)
    assert portfolio_store.revision() == before + 1
    before = portfolio_store.revision()
    portfolio_store.unwatch("NSE:BEL")
    assert portfolio_store.revision() == before + 1


def test_export_leaves_out_backup_revision_and_restore_round_trips(tmp_path):
    portfolio_store.set_holding(BEL, "1234", Decimal("50"), account_name="Zerodha")
    portfolio_store.set_levels(BEL, 300.0, 450.0)
    portfolio_store.set_watch(BEL, 400.0, "09:30", 2.0)
    exported = portfolio_store.export()
    assert "backup_revision" not in exported
    assert exported["revision"] == portfolio_store.revision()

    portfolio_store.FILE.unlink()
    portfolio_store.restore(exported)
    assert portfolio_store.export() == exported
    assert portfolio_store.holdings()[0].quantity == Decimal("50")
    assert portfolio_store.backup_revision() == exported["revision"]


def test_restore_refuses_a_bad_shape_and_changes_nothing():
    portfolio_store.set_holding(BEL, "1234", Decimal("50"))
    before = portfolio_store.export()
    with pytest.raises(portfolio_store.StoreError):
        portfolio_store.restore({"holdings": "x"})
    assert portfolio_store.export() == before


def test_restore_keeps_local_sheet_id_and_copies_the_old_file():
    local = portfolio_store.load()
    local["sheet_id"] = "local_sheet"
    _write_file(local)
    old_bytes = portfolio_store.FILE.read_bytes()
    portfolio_store.restore({"version": 2, "instruments": {}, "accounts": {}, "holdings": [], "levels": {},
                             "watches": {}, "revision": 7})
    assert portfolio_store.load()["sheet_id"] == "local_sheet"
    assert portfolio_store.revision() == 7
    assert portfolio_store.backup_revision() == 7
    assert portfolio_store.FILE.with_name("portfolio.bin.before-restore").read_bytes() == old_bytes


def test_mark_backed_up_sets_the_backup_revision():
    portfolio_store.confirm(BEL)
    portfolio_store.mark_backed_up(portfolio_store.revision())
    assert portfolio_store.backup_revision() == portfolio_store.revision() == 1


# --- restore validates every company, account and number ---

def _valid_export():
    portfolio_store.confirm(BEL)
    portfolio_store.set_holding(BEL, "1234", Decimal("50"), account_name="Zerodha")
    portfolio_store.set_levels(BEL, 300.0, 450.0)
    portfolio_store.set_watch(BEL, 400.0, "09:30", 2.0)
    return portfolio_store.export()


DAMAGED_LISTS = [
    ("instrument is a string", lambda d: d["instruments"].__setitem__("NSE:BEL", "BEL")),
    ("name is a number", lambda d: d["instruments"]["NSE:BEL"].__setitem__("name", 5)),
    ("etf is a word", lambda d: d["instruments"]["NSE:BEL"].__setitem__("etf", "yes")),
    ("account name is a list", lambda d: d["accounts"].__setitem__("1234", ["Zerodha"])),
    ("account key is a number", lambda d: d["accounts"].__setitem__(1234, "Zerodha")),
]


@pytest.mark.parametrize("damage", [case[1] for case in DAMAGED_LISTS], ids=[case[0] for case in DAMAGED_LISTS])
def test_restore_rejects_a_damaged_company_list_or_accounts(damage):
    data = _valid_export()
    before = portfolio_store.FILE.read_bytes()
    damage(data)
    with pytest.raises(portfolio_store.StoreError):
        portfolio_store.restore(data)
    assert portfolio_store.FILE.read_bytes() == before


NUMBER_PLACES = [
    ("holding quantity", lambda d, v: d["holdings"][0].__setitem__("quantity", v)),
    ("holding average", lambda d, v: d["holdings"][0].__setitem__("average", v)),
    ("buy level", lambda d, v: d["levels"]["NSE:BEL"].__setitem__("buy", v)),
    ("sell level", lambda d, v: d["levels"]["NSE:BEL"].__setitem__("sell", v)),
    ("watch reference", lambda d, v: d["watches"]["NSE:BEL"].__setitem__("reference", v)),
    ("watch drop percent", lambda d, v: d["watches"]["NSE:BEL"].__setitem__("drop_percent", v)),
]
BAD_NUMBERS = [0, -1, "NaN", "Infinity", float("inf"), True, 10 ** 400]
BAD_NUMBER_IDS = ["zero", "minus-one", "NaN", "Infinity", "inf", "true", "huge-int"]


@pytest.mark.parametrize("place", [case[1] for case in NUMBER_PLACES], ids=[case[0] for case in NUMBER_PLACES])
@pytest.mark.parametrize("value", BAD_NUMBERS, ids=BAD_NUMBER_IDS)
def test_restore_rejects_numbers_that_are_not_finite_and_positive(place, value):
    data = _valid_export()
    before = portfolio_store.FILE.read_bytes()
    place(data, value)
    with pytest.raises(portfolio_store.StoreError):
        portfolio_store.restore(data)
    assert portfolio_store.FILE.read_bytes() == before


# --- alert state: local only, never exported, no revision change, kept by restore ---

def test_alert_state_is_saved_and_reloaded_without_a_revision_change():
    portfolio_store.confirm(BEL)
    before = portfolio_store.revision()
    state = {"fired": ["NSE:BEL|drop|2565.0000"], "waiting": [{"kind": "drop", "symbol": "NSE:BEL"}],
             "closed_on": "2026-12-30"}
    portfolio_store.save_alert_state(state)
    assert portfolio_store.alert_state() == state
    assert portfolio_store.revision() == before


def test_alert_state_is_not_exported_and_survives_restore():
    portfolio_store.confirm(BEL)
    state = {"fired": ["k"], "waiting": [], "closed_on": ""}
    portfolio_store.save_alert_state(state)
    exported = portfolio_store.export()
    assert "alerts" not in exported
    portfolio_store.restore(exported)
    assert portfolio_store.alert_state() == state


def test_alert_state_defaults_to_nothing_fired_or_waiting():
    assert portfolio_store.alert_state() == {"fired": [], "waiting": [], "closed_on": ""}


def test_damaged_alert_state_is_an_error_and_is_not_overwritten():
    data = portfolio_store.load()
    data["alerts"] = {"fired": "NSE:BEL", "waiting": [], "closed_on": ""}
    _write_file(data)
    before = portfolio_store.FILE.read_bytes()
    with pytest.raises(portfolio_store.StoreError):
        portfolio_store.load()
    assert portfolio_store.FILE.read_bytes() == before


# --- stage 3: CDSL follows (mails and companies the user chooses), and this PC's permission ---

ALPHA = "INE000000002"


def test_old_store_and_old_backup_load():
    _write_file({"version": 2, "sheet_id": "", "instruments": {}, "accounts": {}, "holdings": [], "levels": {},
                 "watches": {}, "revision": 3, "backup_revision": 0})
    assert portfolio_store.load()["follows"] == {"mails": [], "companies": {}}
    assert portfolio_store.cdsl_mails() == set()
    assert portfolio_store.followed() == []
    old_backup = {"instruments": {}, "accounts": {}, "holdings": [], "levels": {}, "watches": {}, "revision": 7}
    portfolio_store.restore(old_backup)
    assert portfolio_store.load()["follows"] == {"mails": [], "companies": {}}
    assert portfolio_store.revision() == 7
    assert "follows" not in old_backup


def test_same_isin_is_added_once():
    portfolio_store.add_cdsl(["m1"], [(ALPHA, "Alpha Co Limited")])
    added = portfolio_store.add_cdsl(["m1", "m2"], [(ALPHA, "Alpha Co Limited"), (ALPHA, "Another Name")])
    assert added == 0
    assert portfolio_store.waiting_companies() == [(ALPHA, "Alpha Co Limited")]
    assert portfolio_store.cdsl_mails() == {"m1", "m2"}
    assert portfolio_store.load()["follows"]["mails"] == ["m1", "m2"]


def test_waiting_companies_keep_the_order_added():
    portfolio_store.add_cdsl(["m1"], [("INE000000004", "Beta Co Limited"), (ALPHA, "Alpha Co Limited")])
    assert portfolio_store.waiting_companies() == [("INE000000004", "Beta Co Limited"), (ALPHA, "Alpha Co Limited")]


def test_known_company_is_not_asked():
    portfolio_store.confirm(BEL)
    _write_file(dict(portfolio_store.load(), holdings=[{
        "account": "1234", "isin": "INE000000006", "symbol": "NSE:DELTA", "company": "Delta Works Limited",
        "quantity": "3", "as_of": "2026-12-30"}]))
    added = portfolio_store.add_cdsl(["m1"], [
        ("INE000000001", "BEL Stock Listing"),             # same ISIN as a confirmed company
        ("INE000000003", "Bharat Electronics Ltd"),        # same name words as a confirmed company
        ("INE000000006", "Something Else"),                # same ISIN as a holding
        ("INE000000007", "Delta Works Ltd"),               # same name words as a holding's company
        ("INE000000008", "Zeta Mills Limited"),            # nothing matches: asked
    ])
    assert added == 1
    assert portfolio_store.waiting_companies() == [("INE000000008", "Zeta Mills Limited")]
    companies = portfolio_store.load()["follows"]["companies"]
    assert [companies[isin]["choice"] for isin in ("INE000000001", "INE000000003", "INE000000006", "INE000000007")] \
        == ["known"] * 4


def test_neither_is_not_asked_again():
    portfolio_store.add_cdsl(["m1"], [(ALPHA, "Alpha Co Limited")])
    portfolio_store.choose(ALPHA, "neither")
    assert portfolio_store.add_cdsl(["m2"], [(ALPHA, "Alpha Co Limited")]) == 0
    assert portfolio_store.waiting_companies() == []
    assert portfolio_store.followed() == []


def test_choose_follows_only_watchlist_and_portfolio():
    portfolio_store.add_cdsl(["m1"], [(ALPHA, "Alpha Co Limited"), ("INE000000004", "Beta Co Limited")])
    portfolio_store.choose(ALPHA, "watchlist", "NSE:ALPHA")
    portfolio_store.choose("INE000000004", "portfolio", "NSE:BETA")
    assert portfolio_store.followed() == [
        portfolio_store.Follow(ALPHA, "Alpha Co Limited", "NSE:ALPHA"),
        portfolio_store.Follow("INE000000004", "Beta Co Limited", "NSE:BETA"),
    ]


def test_choose_checks_its_arguments():
    portfolio_store.add_cdsl(["m1"], [(ALPHA, "Alpha Co Limited")])
    with pytest.raises(ValueError):
        portfolio_store.choose(ALPHA, "known")
    with pytest.raises(ValueError):
        portfolio_store.choose(ALPHA, "")
    with pytest.raises(KeyError):
        portfolio_store.choose("INE000000099", "watchlist")
    assert portfolio_store.waiting_companies() == [(ALPHA, "Alpha Co Limited")]


def test_restore_keeps_mails_and_choices():
    portfolio_store.add_cdsl(["m1"], [(ALPHA, "Alpha Co Limited")])
    portfolio_store.choose(ALPHA, "watchlist", "NSE:ALPHA")
    exported = portfolio_store.export()
    assert exported["follows"] == {"mails": ["m1"], "companies": {
        ALPHA: {"name": "Alpha Co Limited", "symbol": "NSE:ALPHA", "choice": "watchlist"}}}
    portfolio_store.FILE.unlink()
    portfolio_store.restore(exported)
    assert portfolio_store.cdsl_mails() == {"m1"}
    assert portfolio_store.followed() == [portfolio_store.Follow(ALPHA, "Alpha Co Limited", "NSE:ALPHA")]
    assert portfolio_store.export() == exported


def test_restore_does_not_carry_permission():
    assert portfolio_store.cdsl_allowed() is False
    crafted = portfolio_store.export()
    crafted["cdsl_allowed"] = True
    portfolio_store.restore(crafted)
    assert portfolio_store.cdsl_allowed() is False
    before = portfolio_store.revision()
    portfolio_store.allow_cdsl()
    assert portfolio_store.cdsl_allowed() is True
    assert portfolio_store.revision() == before
    portfolio_store.restore(portfolio_store.export())
    assert portfolio_store.cdsl_allowed() is True
    assert "cdsl_allowed" not in portfolio_store.export()


def test_no_quantity_is_stored():
    portfolio_store.add_cdsl(["m1"], [(ALPHA, "Alpha Co Limited")])
    portfolio_store.choose(ALPHA, "portfolio", "NSE:ALPHA")
    entry = portfolio_store.load()["follows"]["companies"][ALPHA]
    assert set(entry) == {"name", "symbol", "choice"}
    assert "quantity" not in portfolio_store.export()["follows"]
