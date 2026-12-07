"""Same-day filings in the facts layer (backlog #719 item 1): an amendment filed the same day as
the one original it amends comes after it; any other same-day pair keeps the accession order."""

from datetime import date

import pytest

from domains.fundamentals import facts
from domains.fundamentals.facts import (
    get_reported_facts,
    item_recasts,
    same_filing_annual_comparisons,
    side_of_recast,
    version_dates,
)
from tests.fundamentals.conftest import TEST_CIK

DAY = "2027-05-03"
FY2026 = (date(2026, 1, 1), date(2026, 12, 31))
FY2025 = (date(2025, 1, 1), date(2025, 12, 31))
Q1_2027 = (date(2027, 1, 1), date(2027, 3, 31))
# accession numbers on both sides of each other, so no test passes by accession order alone
LOW, HIGH = "0000000123-27-000001", "0000000123-27-000009"


def add(conn, value, accession, form, period=FY2026, filed_at=DAY):
    """One revenue row, labelled by its own period (a quarter Q1, a year FY)."""
    fy, fp = period[1].year, "FY" if (period[1] - period[0]).days > 300 else "Q1"
    conn.execute(
        "INSERT INTO financial_facts (cik, xbrl_concept, period_start, period_end, fiscal_year, "
        "fiscal_period, value, unit, form, accession_no, filed_at) "
        "VALUES (?, 'us-gaap:Revenues', ?, ?, ?, ?, ?, 'USD', ?, ?, ?)",
        (TEST_CIK, *(d.isoformat() for d in period), fy, fp, value, form, accession, filed_at),
    )


def label(conn, accession, form, fy=2026, fp="FY", filed_at=DAY):
    end = None if fy is None else f"{fy}-12-31" if fp == "FY" else f"{fy}-03-31"
    conn.execute(
        "INSERT INTO filing_labels (cik, accession_no, form, filed_at, period_end, "
        "filed_fiscal_year, filed_fiscal_period, fiscal_year, fiscal_period) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (TEST_CIK, accession, form, filed_at, end, fy, fp, fy, fp),
    )


def filing(conn, accession, form, values, fy=2026, fp="FY", filed_at=DAY, labelled=True):
    """One filing: `values` maps a period to its revenue; the label is the SEC's fy/fp."""
    for period, value in values.items():
        add(conn, value, accession, form, period, filed_at)
    if labelled:
        label(conn, accession, form, fy, fp, filed_at)


def revenue(conn, period=FY2026, as_of="2027-12-31", mode="latest"):
    (fact,) = [
        f
        for f in get_reported_facts(conn, TEST_CIK, ["revenue"], as_of, mode)
        if (f.period_start, f.period_end) == period
    ]
    return fact


@pytest.mark.parametrize("original, amendment", [(LOW, HIGH), (HIGH, LOW)])
def test_a_same_day_amendment_is_read_after_its_10k(ingested, original, amendment):
    conn, _ = ingested
    filing(conn, original, "10-K", {FY2026: 500, FY2025: 400})
    filing(conn, amendment, "10-K/A", {FY2026: 510, FY2025: 400})
    latest = revenue(conn)
    assert (latest.value, latest.accession_no, latest.restated) == (510, amendment, True)
    first = revenue(conn, mode="first_reported")
    assert (first.value, first.accession_no) == (500, original)
    assert facts._later_same_day(conn, TEST_CIK, date(2027, 12, 31)) == [amendment]


@pytest.mark.parametrize("original, amendment", [(LOW, HIGH), (HIGH, LOW)])
def test_a_same_day_amendment_is_read_after_its_10q(ingested, original, amendment):
    conn, _ = ingested
    filing(conn, original, "10-Q", {Q1_2027: 120}, fy=2027, fp="Q1")
    filing(conn, amendment, "10-Q/A", {Q1_2027: 125}, fy=2027, fp="Q1")
    assert revenue(conn, Q1_2027).value == 125
    assert revenue(conn, Q1_2027, mode="first_reported").value == 120


@pytest.mark.parametrize("original, amendment", [(LOW, HIGH), (HIGH, LOW)])
def test_the_annual_comparison_takes_the_same_day_amendment(ingested, original, amendment):
    conn, _ = ingested
    filing(conn, original, "10-K", {FY2026: 500, FY2025: 400})
    filing(conn, amendment, "10-K/A", {FY2026: 510, FY2025: 400})
    (pair, *_) = same_filing_annual_comparisons(conn, TEST_CIK, "revenue", "2027-12-31")
    assert (pair.fiscal_year, pair.current.value) == (2026, 510)
    assert pair.current.accession_no == amendment


def test_a_cover_date_does_not_unpair_an_amendment(ingested):
    # P&G's 10-K/A of 2020-08-07: its latest row is a cover instant (2020-07-31), the year ends
    # 2020-06-30; the pair is made on the SEC's fy/fp, not on any row's date
    conn, _ = ingested
    filing(conn, HIGH, "10-K", {FY2026: 500})
    filing(conn, LOW, "10-K/A", {FY2026: 510})
    conn.execute(
        "INSERT INTO financial_facts (cik, xbrl_concept, period_start, period_end, fiscal_year, "
        "fiscal_period, value, unit, form, accession_no, filed_at) VALUES "
        "(?, 'dei:EntityCommonStockSharesOutstanding', NULL, '2027-02-20', 2026, 'FY', 9, "
        "'shares', '10-K/A', ?, ?)",
        (TEST_CIK, LOW, DAY),
    )
    assert revenue(conn).value == 510


def test_other_same_day_pairs_keep_the_accession_order(ingested):
    conn, _ = ingested
    # Apple, 2010-01-25: a 10-K/A of the year beside the next quarter's 10-Q, which repeats
    # the year; neither amends the other, so the higher accession number is read last, as before
    filing(conn, HIGH, "10-K/A", {FY2026: 510})
    filing(conn, LOW, "10-Q", {FY2026: 505, Q1_2027: 120}, fy=2027, fp="Q1")
    assert revenue(conn).value == 510
    assert facts._later_same_day(conn, TEST_CIK, date(2027, 12, 31)) == []


@pytest.mark.parametrize(
    "amendment_label",
    [
        dict(fy=2025, fp="FY"),  # an amendment of last year's 10-K, filed beside this year's
        dict(fy=None, fp=None),  # no fy/fp on the label
        None,  # no label row at all
    ],
)
def test_an_amendment_not_paired_keeps_the_accession_order(ingested, amendment_label):
    conn, _ = ingested
    filing(conn, HIGH, "10-K", {FY2026: 500})
    filing(conn, LOW, "10-K/A", {FY2026: 510}, labelled=False)
    if amendment_label is not None:
        label(conn, LOW, "10-K/A", **amendment_label)
    assert revenue(conn).value == 500
    assert facts._later_same_day(conn, TEST_CIK, date(2027, 12, 31)) == []


def test_the_tier_is_read_from_filings_public_on_the_as_of_date(ingested):
    conn, _ = ingested
    filing(conn, HIGH, "10-K", {FY2026: 500})
    filing(conn, LOW, "10-K/A", {FY2026: 510})
    # a 10-K filed the next day: on the as-of date before it the day is ordered, and it does not
    # join the earlier day's group after
    filing(conn, "0000000123-27-000005", "10-K", {FY2025: 401}, fy=2025, filed_at="2027-05-04")
    assert facts._later_same_day(conn, TEST_CIK, date(2027, 5, 2)) == []
    assert facts._later_same_day(conn, TEST_CIK, date(2027, 5, 3)) == [LOW]
    assert facts._later_same_day(conn, TEST_CIK, date(2027, 5, 4)) == [LOW]
    assert revenue(conn, as_of="2027-05-03").value == 510


def test_a_period_the_amendment_reported_sits_after_a_recast_in_it(ingested):
    # Pinned by #719 as "one moment"; with the day ordered (#765 item 1) it still reads "after",
    # correctly: the amendment that made the recast reported the period too (the rule is
    # "reported in the recast's filing or later"). A period only the original reported reads
    # "before": tests/fundamentals/test_same_day_tiers.py.
    conn, _ = ingested
    filing(conn, "0000000123-26-000777", "10-K", {FY2025: 400}, fy=2025, filed_at="2026-03-01")
    filing(conn, HIGH, "10-K", {FY2026: 500, FY2025: 400})
    filing(conn, LOW, "10-K/A", {FY2026: 500, FY2025: 300})
    recasts = item_recasts(conn, TEST_CIK, "revenue", "2027-12-31")
    # found in the amendment, which comes after its 10-K (no recast is found in the 10-K)
    (recast,) = [r for r in recasts if r.filed_at == date(2027, 5, 3)]
    assert recast.accession_no == LOW
    first = revenue(conn, FY2025, mode="first_reported")
    versions = version_dates(conn, TEST_CIK, "revenue", "2027-12-31")
    side = side_of_recast(first, recast, versions, facts.filing_dates(conn, TEST_CIK))
    assert side == "after"


def test_ingest_labels_every_filing_the_facts_hold(ingested):
    # the same-day order reads `filing_labels` (one row per filing) to find a day's filings, so
    # every filing in `financial_facts` must have a label
    conn, _ = ingested
    in_facts = {r[0] for r in conn.execute("SELECT DISTINCT accession_no FROM financial_facts")}
    labelled = {r[0] for r in conn.execute("SELECT accession_no FROM filing_labels")}
    assert in_facts and in_facts <= labelled
