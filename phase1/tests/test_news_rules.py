"""Which companies the owner's news is about, and how each announcement is levelled. Made-up companies only
(Example Industries Limited, NSE:EXAMPLE, BOM:599999). No network, no model."""

from decimal import Decimal

import pytest

import news_rules
from news_feeds import Item
from news_rules import Company
from instruments import Instrument
from portfolio_store import Follow, Holding

NSE_LINK = "https://nsearchives.nseindia.com/corporate/EXAMPLE_01012027073415_Filing.pdf"
CONCALL = "Analysts/Institutional Investor Meet/Con. Call Updates"
EXAMPLE = Company("NSE:EXAMPLE", "Example Industries Limited")


def _item(source="nse", company="Example Industries Limited", scrip="EXAMPLE", category="General Updates",
          text="Example text", link=NSE_LINK, at="2027-01-01T07:34:15+05:30"):
    return Item(source, company, scrip, category, text, link, at)


def test_companies_union_without_duplicates():
    holdings = [Holding("1234", "INE000000001", "NSE:EXAMPLE", "Example Industries Limited", Decimal("5"),
                        "2027-01-01")]
    follows = [Follow("INE000000002", "Example Industries Limited", "NSE:EXAMPLE"),
               Follow("INE000000003", "Example Bank", "")]
    known = [Instrument("INE000000001", "NSE:EXAMPLE", "Example Industries Limited"),
             Instrument("INE000000004", "BOM:599999", "Example Industries Limited")]
    result = news_rules.companies(holdings, ["NSE:EXAMPLE", "BOM:599999"], follows, known)
    assert [(c.symbol, c.name) for c in result] == [
        ("NSE:EXAMPLE", "Example Industries Limited"),
        ("BOM:599999", "Example Industries Limited"),
        ("", "Example Bank"),
    ]


def test_entry_with_no_name_and_no_symbol_is_left_out():
    follows = [Follow("INE000000003", "", "")]
    assert news_rules.companies([], [], follows, []) == []


def test_longer_name_is_not_matched():
    item = _item(company="Example Industries Finance Limited", scrip="EXFIN")
    assert news_rules.match(item, [EXAMPLE]) is None


def test_ltd_equals_limited():
    item = _item(company="Example Industries Ltd.", scrip="XX")
    assert news_rules.match(item, [EXAMPLE]) == EXAMPLE


def test_sample_india_is_not_matched_by_a_word_of_it():
    sample_india = Company("NSE:SAMPLEIND", "Sample India Limited")
    item = _item(source="et", company="", scrip="", category="", text="Sample prices rise sharply this week")
    assert news_rules.match(item, [sample_india]) is None
    named = _item(company="Sample India Ltd", scrip="", category="")
    assert news_rules.match(named, [sample_india]) == sample_india


def test_different_names_do_not_compare_equal():
    sample_india = Company("NSE:SAMPLEIND", "Sample India Limited")
    assert news_rules.match(_item(company="Sample Ltd", scrip="", category=""), [sample_india]) is None


def test_ampersand_and_and_are_alike():
    sons = Company("NSE:SAMPLESONS", "Sample & Sons Limited")
    assert news_rules.match(_item(company="Sample and Sons Ltd", scrip="", category=""), [sons]) == sons


def test_company_and_co_are_alike():
    example = Company("NSE:EXCO", "Example Company Limited")
    assert news_rules.match(_item(company="Example Co Ltd", scrip="", category=""), [example]) == example


def test_nse_scrip_matches_the_symbol():
    assert news_rules.match(_item(company="Something Else", scrip="EXAMPLE"), [EXAMPLE]) == EXAMPLE


def test_bse_matches_only_bom_symbol():
    bom = Company("BOM:599999", "Example Industries Limited")
    nse_same_code = Company("NSE:599999", "Example Industries Limited")
    item = _item(source="bse", company="Example Industries Limited", scrip="599999", category="")
    assert news_rules.match(item, [nse_same_code]) is None
    assert news_rules.match(item, [nse_same_code, bom]) == bom


def test_et_short_name_not_matched():
    short = Company("NSE:ABC", "ABC")
    item = _item(source="et", company="", scrip="", category="", text="ABC wins a large order")
    assert news_rules.match(item, [short]) is None


def test_et_full_name_matched_and_longer_name_not():
    finance_text = _item(source="et", company="", scrip="", category="",
                         text="Example Industries Finance Limited wins a loan book")
    assert news_rules.match(finance_text, [EXAMPLE]) is None
    held_text = _item(source="et", company="", scrip="", category="",
                      text="Example Industries Limited shares rise after order win")
    assert news_rules.match(held_text, [EXAMPLE]) == EXAMPLE


NOW_CATEGORIES = [
    "Outcome of Board Meeting", "Integrated Filing- Financial", "Dividend", "Bonus", "Stock split", "Buyback",
    "Public Announcement - Buyback of Shares", "Post Buyback Public Announcement", "Closure of Buy Back",
    "Rights Issue", "Investor Presentation", "Record Date", "Revised Record date", "Action(s) taken or orders passed",
    "Action(s) initiated or orders passed", "Credit Rating", "Credit Rating- New", "Credit Rating- Revision",
    "Credit Rating- Others", "Bagging/Receiving of orders/contracts", "Awarding of order(s)/contract(s)",
    "Change in Management", "Appointment", "Resignation", "Resignation of Director/KMP/SMP", "Cessation",
    "Change in Director(s)", "Change in Auditors", "Resignation of Statutory Auditor", "Retirement", "Demise",
    "Corporate Insolvency Resolution Process", "Fraud/Default/Arrest", "Defaults on Payment of Interest/Principal",
    "Delisting", "Voluntary Delisting", "Suspension of Trading", "Disruption of Operations",
    "Strikes/Lockouts/Disturbances",
    "Granting/withdrawal/surrender/cancellation/suspension of key licenses/ regulatory approvals",
]
SKIP_CATEGORIES = [
    "Trading Window", "Copy of Newspaper Publication", "Shareholders meeting", "ESOP/ESOS/ESPS",
    "Declaration of NAV", "Allotment of Securities",
    "Certificate under SEBI (Depositories and Participants) Regulations, 2018", "Loss of Share Certificates",
    "Issue of Duplicate Share Certificate", "Registrar & Share Transfer Agent Update", "Address Change",
    "Trading Plan under PIT", "Structural Digital Database", "Amendment to AOA/MOA", "Corrigendum",
    "Change in Company Secretary/Compliance Officer", "Committee Meeting Updates",
    "Clarification - Financial Results", "Reply to Clarification- Financial results",
]


def test_level_table():
    for category in NOW_CATEGORIES:
        assert news_rules.level(_item(category=category)) == "now", category
    for category in SKIP_CATEGORIES:
        assert news_rules.level(_item(category=category)) == "skip", category
    assert news_rules.level(_item(category="General Updates")) == "model"
    assert news_rules.level(_item(category="Updates")) == "model"
    assert news_rules.level(_item(category="Some New Category")) == "evening"
    assert news_rules.level(_item(source="et", company="", scrip="", category="", text="x")) == "news"
    assert news_rules.level(_item(source="nse_actions", category="Corporate action")) == "now"


def test_bse_levels():
    bse = dict(source="bse", category="")
    assert news_rules.level(_item(text="Monthly NAV of the scheme", **bse)) == "skip"
    assert news_rules.level(_item(text="Unit movement in the fund", **bse)) == "skip"
    assert news_rules.level(_item(text="Trading window closure", **bse)) == "skip"
    assert news_rules.level(_item(text="Copy of newspaper publication", **bse)) == "skip"
    assert news_rules.level(_item(text="Order received from a customer", **bse)) == "model"


def test_concall_transcript_is_now():
    assert news_rules.level(_item(category=CONCALL, text="Transcript of earnings call")) == "now"
    assert news_rules.level(_item(category=CONCALL, text="Audio recording of the con. call")) == "now"


def test_plain_analyst_meet_is_skipped():
    assert news_rules.level(_item(category=CONCALL, text="Intimation of analyst meet")) == "skip"


def test_results_labelled_earnings():
    assert news_rules.label(_item(category="Integrated Filing- Financial")) == "Earnings"
    assert news_rules.label(_item(category="Outcome of Board Meeting",
                                  text="Approved financial results for the quarter")) == "Earnings"
    assert news_rules.label(_item(category="Outcome of Board Meeting", text="Dividend declared")) == \
        "Outcome of Board Meeting"
    assert news_rules.label(_item(category="Credit Rating- Revision")) == "Credit Rating- Revision"


@pytest.mark.parametrize("text, direction", [
    ("Rating upgradation to AA- from A+", "upgrade"),
    ("CRISIL has downgraded the rating", "downgrade"),
    ("upgraded and downgraded on two facilities", ""),
    ("Rating reaffirmed at AA", "reaffirmed"),
    ("Rating assigned for new facility", ""),
])
def test_rating_direction(text, direction):
    assert news_rules.rating_direction(text) == direction


def test_key_is_stable_and_depends_on_the_text():
    first = news_rules.key(_item(text="Dividend of Rs 2"))
    assert first == news_rules.key(_item(text="Dividend of Rs 2"))
    assert first != news_rules.key(_item(text="Dividend of Rs 3"))
    assert len(first) == 64
