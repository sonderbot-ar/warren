"""Figures a 10-K may have filed under the wrong fiscal year (backlog #613 item 1).

Test Corp's ingested fixture has no figure of this shape. Each test adds annual facts by hand in
the shape of Coca-Cola's FY2016 10-K: a loss of 320 on paying debt off early, filed for 2015 in
the FY2015 10-K, and the same 320 filed for 2016 in the FY2016 10-K, which gives 2015 none.
"""

from datetime import date

import pytest

from domains.fundamentals import quality
from domains.fundamentals.misdating import misdating_candidates
from domains.fundamentals.quality import build_report
from tests.fundamentals.conftest import TEST_CIK

TAG = "us-gaap:GainsLossesOnExtinguishmentOfDebt"
FY2015_10K = ("0000000123-16-000001", "2016-02-25")
FY2016_10K = ("0000000123-17-000001", "2017-02-24")
FY2017_10K = ("0000000123-18-000001", "2018-02-23")
LATE = date(2026, 1, 1)


def add(conn, year, value, filing, tag=TAG, period="FY", unit="USD", form="10-K"):
    accession, filed_at = filing
    start, end = (
        (f"{year}-01-01", f"{year}-12-31")
        if period == "FY"
        else (
            f"{year}-01-01",
            f"{year}-03-31",
        )
    )
    conn.execute(
        "INSERT INTO financial_facts (cik, xbrl_concept, period_start, period_end, fiscal_year, "
        "fiscal_period, value, unit, form, accession_no, filed_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (TEST_CIK, tag, start, end, year, period, value, unit, form, accession, filed_at),
    )


def found(conn, as_of=LATE):
    return [
        (c.canonical_name, c.fiscal_year, c.value, c.accession_no)
        for c in misdating_candidates(conn, TEST_CIK, as_of)
    ]


@pytest.fixture
def ko_shape(ingested):
    conn, _ = ingested
    add(conn, 2015, -320, FY2015_10K)
    add(conn, 2016, -320, FY2016_10K)
    return conn


def test_the_fixture_alone_has_no_candidate(ingested):
    conn, _ = ingested
    assert found(conn) == []


def test_the_coca_cola_shape_is_found(ko_shape):
    [c] = misdating_candidates(ko_shape, TEST_CIK, LATE)
    assert (c.ticker, c.canonical_name, c.xbrl_concept) == (
        "TST",
        "debt_extinguishment_in_interest",
        TAG,
    )
    assert (c.fiscal_year, c.value, c.stated_fiscal_year) == (2016, -320, 2015)
    assert (c.accession_no, c.filed_at, c.form) == (*FY2016_10K, "10-K")
    assert (c.prior_accession_no, c.prior_filed_at) == FY2015_10K


def test_not_found_when_the_filing_also_gives_the_year_before_the_same_figure(ko_shape):
    add(ko_shape, 2015, -320, FY2016_10K)  # the FY2016 10-K states both years: a true repeat
    assert found(ko_shape) == []


def test_found_when_the_filing_gives_the_year_before_another_figure(ko_shape):
    add(ko_shape, 2015, -300, FY2016_10K)
    assert len(found(ko_shape)) == 1


def test_not_found_when_another_filing_gives_the_year_the_same_figure(ko_shape):
    add(ko_shape, 2017, -10, FY2017_10K)  # the FY2017 10-K, on its own year
    add(ko_shape, 2016, -320, FY2017_10K)  # corroborated by a later 10-K
    assert found(ko_shape) == []
    assert len(found(ko_shape, as_of=date(2017, 3, 1))) == 1  # before that 10-K was public


def test_found_when_another_filing_gives_the_year_a_different_figure(ko_shape):
    add(ko_shape, 2016, 0, FY2017_10K)
    assert len(found(ko_shape)) == 1


def test_the_earlier_figure_must_be_filed_before(ingested):
    conn, _ = ingested
    add(conn, 2016, -320, FY2017_10K)
    add(conn, 2015, -320, ("0000000123-19-000001", "2019-02-21"))  # the year before, filed after
    assert found(conn) == []


def test_the_earlier_figure_must_be_in_another_filing(ingested):
    conn, _ = ingested
    add(conn, 2015, -320, FY2016_10K)
    add(conn, 2016, -320, FY2016_10K)
    assert found(conn) == []


def test_a_zero_is_never_a_candidate(ingested):
    conn, _ = ingested
    add(conn, 2015, 0, FY2015_10K)
    add(conn, 2016, 0, FY2016_10K)
    assert found(conn) == []


@pytest.mark.parametrize("value", [-321, -319.9999, 320])
def test_figures_must_be_exactly_equal(ingested, value):
    conn, _ = ingested
    add(conn, 2015, -320, FY2015_10K)
    add(conn, 2016, value, FY2016_10K)
    assert found(conn) == []


def test_point_in_time(ko_shape):
    assert found(ko_shape, as_of=date(2017, 2, 23)) == []  # the FY2016 10-K is not public yet
    assert len(found(ko_shape, as_of=date(2017, 2, 24))) == 1  # public on its filing day


def test_another_tag_of_the_same_item_is_not_compared(ingested):
    conn, _ = ingested
    add(conn, 2015, 50, FY2015_10K, tag="us-gaap:InterestExpense")
    add(conn, 2016, 50, FY2016_10K, tag="us-gaap:InterestExpenseNonoperating")
    assert found(conn) == []
    add(conn, 2016, 50, FY2017_10K, tag="us-gaap:InterestExpense")
    # on its own tag the FY2017 10-K gives 2016 the figure 2015 had, so it is found there
    assert found(conn) == [("interest_expense", 2016, 50, FY2017_10K[0])]


def test_quarters_are_not_scanned(ingested):
    conn, _ = ingested
    add(conn, 2015, -320, FY2015_10K, period="Q1")
    add(conn, 2016, -320, FY2016_10K, period="Q1")
    assert found(conn) == []


def test_one_candidate_per_filing_and_sorted(ko_shape):
    add(ko_shape, 2018, 27, ("0000000123-19-000001", "2019-02-21"))
    add(ko_shape, 2019, 27, ("0000000123-21-000001", "2021-02-25"))
    assert [c[1] for c in found(ko_shape)] == [2016, 2019]


def test_the_quality_report_lists_candidates(ko_shape, monkeypatch):
    monkeypatch.setattr(quality, "FISCAL_YEARS", range(2023, 2025))
    report = build_report(ko_shape, "TST", as_of=LATE, known_gaps=[])
    markdown = report.to_markdown()
    assert "- Possible misdated figures: 1 (informational; see below)" in markdown
    section = markdown[markdown.index("## Possible misdated figures") :]
    assert "**debt_extinguishment_in_interest** FY2016: -0M" in section
    assert FY2016_10K[0] in section and FY2015_10K[0] in section
    assert "does its text put the figure in 2015?" in section
    assert "https://www.sec.gov/Archives/edgar/data/123/000000012317000001/" in section


def test_the_quality_report_says_none(ingested, monkeypatch):
    conn, _ = ingested
    monkeypatch.setattr(quality, "FISCAL_YEARS", range(2023, 2025))
    markdown = build_report(conn, "TST", as_of=LATE, known_gaps=[]).to_markdown()
    assert "- Possible misdated figures: 0" in markdown
    section = markdown[markdown.index("## Possible misdated figures") :]
    assert section.rstrip().endswith("None.")


def test_candidates_do_not_change_the_report_exit_code(ko_shape, monkeypatch):
    monkeypatch.setattr(quality, "FISCAL_YEARS", range(2023, 2025))
    with_candidate = build_report(ko_shape, "TST", as_of=LATE, known_gaps=[])
    assert with_candidate.misdating
    assert "misdat" not in " ".join(g.reason or "" for g in with_candidate.gaps)
    without = build_report(ko_shape, "TST", as_of=date(2016, 3, 1), known_gaps=[])
    assert not without.misdating
    assert len(with_candidate.unexplained) == len(
        build_report(ko_shape, "TST", as_of=LATE, known_gaps=[]).unexplained
    )


def test_an_amendment_of_the_same_report_does_not_corroborate(ko_shape):
    # a 10-K/A filed the next day re-files the FY2016 10-K: a copy, not a second source
    amendment = ("0000000123-17-000002", "2017-02-25")
    add(ko_shape, 2016, -320, amendment)
    assert [c[3] for c in found(ko_shape)] == [FY2016_10K[0], amendment[0]]


def test_a_fact_with_no_fiscal_year_is_skipped(ko_shape):
    ko_shape.execute(
        "UPDATE financial_facts SET fiscal_year = NULL WHERE accession_no = ?", (FY2016_10K[0],)
    )
    assert found(ko_shape) == []


# Two years back (backlog #623 item 1): 2014's figure in the FY2014 10-K filed again for 2016 in
# the FY2016 10-K, which gives 2014 and 2015 no equal figure.
FY2014_10K = ("0000000123-15-000001", "2015-02-26")


@pytest.fixture
def two_back(ingested):
    conn, _ = ingested
    add(conn, 2014, -320, FY2014_10K)
    add(conn, 2016, -320, FY2016_10K)
    return conn


def test_the_coca_cola_shape_is_one_year_back(ko_shape):
    [c] = misdating_candidates(ko_shape, TEST_CIK, LATE)
    assert c.shift == 1


def test_a_figure_two_years_back_is_found(two_back):
    [c] = misdating_candidates(two_back, TEST_CIK, LATE)
    assert (c.fiscal_year, c.shift, c.stated_fiscal_year) == (2016, 2, 2014)
    assert (c.accession_no, c.prior_accession_no, c.prior_filed_at) == (
        FY2016_10K[0],
        *FY2014_10K,
    )


def test_found_two_back_when_the_filing_gives_those_years_other_figures(two_back):
    add(two_back, 2014, -300, FY2016_10K)
    add(two_back, 2015, -310, FY2016_10K)
    assert [(c[1], c[3]) for c in found(two_back)] == [(2016, FY2016_10K[0])]


def test_not_found_two_back_when_the_filing_also_gives_that_year_the_figure(two_back):
    add(two_back, 2014, -320, FY2016_10K)
    assert found(two_back) == []


def test_not_found_two_back_when_the_filing_gives_the_year_between_the_figure(two_back):
    add(two_back, 2015, -320, FY2016_10K)  # 320 for 2015 and 2016 in one 10-K: a repeat
    # 2016 is not proposed; 2015's figure is, one year back, as before #623
    assert [(c[1], c[3]) for c in found(two_back)] == [(2015, FY2016_10K[0])]


def test_not_found_two_back_when_another_filing_gives_the_year_the_figure(two_back):
    add(two_back, 2017, -10, FY2017_10K)
    add(two_back, 2016, -320, FY2017_10K)
    assert found(two_back) == []
    assert len(found(two_back, as_of=date(2017, 3, 1))) == 1


def test_two_back_the_earlier_figure_must_be_filed_before(ingested):
    conn, _ = ingested
    add(conn, 2016, -320, FY2016_10K)
    add(conn, 2014, -320, ("0000000123-19-000001", "2019-02-21"))
    assert found(conn) == []


def test_three_years_back_is_not_scanned(ingested):
    conn, _ = ingested
    add(conn, 2013, -320, ("0000000123-14-000001", "2014-02-27"))
    add(conn, 2016, -320, FY2016_10K)
    assert found(conn) == []


def test_a_fact_with_both_shapes_is_proposed_once_one_year_back(ko_shape):
    add(ko_shape, 2014, -320, FY2014_10K)
    by_year = {c.fiscal_year: c for c in misdating_candidates(ko_shape, TEST_CIK, LATE)}
    assert sorted(by_year) == [2015, 2016]  # 2015 is itself 2014's figure, one year back
    c = by_year[2016]
    assert (c.fiscal_year, c.shift, c.stated_fiscal_year) == (2016, 1, 2015)
    assert c.prior_accession_no == FY2015_10K[0]


def test_the_quality_report_names_the_year_two_back(two_back, monkeypatch):
    monkeypatch.setattr(quality, "FISCAL_YEARS", range(2023, 2025))
    markdown = build_report(two_back, "TST", as_of=LATE, known_gaps=[]).to_markdown()
    section = markdown[markdown.index("## Possible misdated figures") :]
    assert "the same as FY2014 in " + FY2014_10K[0] in section
    assert "does its text put the figure in 2014?" in section


# A filing's year is its own period's (backlog #623 item 4), from `filing_labels`, not the newest
# year it gives an annual figure for. No fact can end after its filing (migration 0003), so the old
# guess can only fall short of the own year: a filing whose annual figures are all comparatives,
# such as a 10-Q that repeats last year's total, or a 10-K whose own-year lines the scan skips.
Q1_2017_10Q = ("0000000123-17-000005", "2017-05-04")


def label(conn, filing, year, form="10-K", period="FY"):
    accession, filed_at = filing
    end = {"FY": f"{year}-12-31", "Q1": f"{year}-03-31"}[period] if year is not None else None
    period = period if year is not None else None
    conn.execute(
        "INSERT INTO filing_labels (cik, accession_no, form, filed_at, period_end, "
        "filed_fiscal_year, filed_fiscal_period, fiscal_year, fiscal_period) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (TEST_CIK, accession, form, filed_at, end, year, period, year, period),
    )


@pytest.fixture
def repeated_in_a_10q(ko_shape):
    """The next year's first 10-Q repeats 2016's figure, and gives no other annual figure."""
    add(ko_shape, 2016, -320, Q1_2017_10Q, form="10-Q")
    return ko_shape


def test_a_10q_on_the_next_year_corroborates(repeated_in_a_10q):
    label(repeated_in_a_10q, FY2015_10K, 2015)
    label(repeated_in_a_10q, FY2016_10K, 2016)
    label(repeated_in_a_10q, Q1_2017_10Q, 2017, form="10-Q", period="Q1")
    assert found(repeated_in_a_10q) == []  # another year's report gives 2016 the figure


def test_without_labels_the_newest_annual_year_is_the_fallback(repeated_in_a_10q):
    # the guess puts the 10-Q in 2016, the 10-K's year, so neither corroborates the other
    assert [(c[1], c[3]) for c in found(repeated_in_a_10q)] == [
        (2016, FY2016_10K[0]),
        (2016, Q1_2017_10Q[0]),
    ]


def test_a_label_with_no_fiscal_year_is_the_fallback(repeated_in_a_10q):
    label(repeated_in_a_10q, FY2016_10K, 2016)
    label(repeated_in_a_10q, Q1_2017_10Q, None, form="10-Q")
    assert len(found(repeated_in_a_10q)) == 2


def test_a_10k_whose_annual_figures_are_all_comparatives(ko_shape):
    add(ko_shape, 2016, -320, FY2017_10K)  # the FY2017 10-K's only annual figure in the scan
    assert len(found(ko_shape)) == 2  # the guess puts the FY2017 10-K in 2016
    label(ko_shape, FY2016_10K, 2016)
    label(ko_shape, FY2017_10K, 2017)
    assert found(ko_shape) == []


def test_labels_are_read_as_of_the_date(repeated_in_a_10q):
    label(repeated_in_a_10q, FY2016_10K, 2016)
    label(repeated_in_a_10q, Q1_2017_10Q, 2017, form="10-Q", period="Q1")
    # before the 10-Q was public, nothing corroborates the FY2016 10-K's 2016 figure
    assert [(c[1], c[3]) for c in found(repeated_in_a_10q, as_of=date(2017, 3, 1))] == [
        (2016, FY2016_10K[0])
    ]


def test_an_amendment_with_its_10k_period_is_still_a_copy(ko_shape):
    amendment = ("0000000123-17-000002", "2017-02-25")
    add(ko_shape, 2016, -320, amendment, form="10-K/A")
    label(ko_shape, FY2016_10K, 2016)
    label(ko_shape, amendment, 2016, form="10-K/A")
    assert [c[3] for c in found(ko_shape)] == [FY2016_10K[0], amendment[0]]


def test_labels_agreeing_with_the_guess_change_nothing(ko_shape):
    before = misdating_candidates(ko_shape, TEST_CIK, LATE)
    label(ko_shape, FY2015_10K, 2015)
    label(ko_shape, FY2016_10K, 2016)
    assert misdating_candidates(ko_shape, TEST_CIK, LATE) == before
    assert len(before) == 1
