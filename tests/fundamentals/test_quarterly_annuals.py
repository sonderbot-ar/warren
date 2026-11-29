"""Annual figures in quarterly filings, far from the 10-Ks' figure (backlog #646).

Test Corp's ingested fixture has no 10-Q annual figure. Each test adds facts by hand in the shape
of Caterpillar's Q1 2011 10-Q: amortization of 76 for 2010 in the FY2010 10-K (dated from the day
before the year, as Caterpillar's was) and 15 dated over all of 2010 in the next Q1 10-Q.
"""

from datetime import date

import pytest

from domains.fundamentals.quality import build_report
from domains.fundamentals.quarterly_annuals import annual_figures_in_quarterly_filings
from tests.fundamentals.conftest import TEST_CIK

TAG = "us-gaap:AmortizationOfIntangibleAssets"
FY2010_10K = ("0000000123-11-000001", "2011-02-22", "10-K")
Q1_2011_10Q = ("0000000123-11-000002", "2011-05-09", "10-Q")
FY2011_10K = ("0000000123-12-000001", "2012-02-21", "10-K")
LATE = date(2026, 1, 1)


def add(conn, value, filing, year=2010, tag=TAG, start=None, unit="USD", period="FY"):
    accession, filed_at, form = filing
    conn.execute(
        "INSERT INTO financial_facts (cik, xbrl_concept, period_start, period_end, fiscal_year, "
        "fiscal_period, value, unit, form, accession_no, filed_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            TEST_CIK,
            tag,
            start or f"{year}-01-01",
            f"{year}-12-31",
            year,
            period,
            value,
            unit,
            form,
            accession,
            filed_at,
        ),
    )


def found(conn, as_of=LATE):
    scan = annual_figures_in_quarterly_filings(conn, TEST_CIK, as_of)
    return [(f.fiscal_year, f.value, f.accession_no) for f in scan.findings], scan.without_10k


@pytest.fixture
def cat_shape(ingested):
    conn, _ = ingested
    add(conn, 76e6, FY2010_10K, start="2009-12-31")
    add(conn, 15e6, Q1_2011_10Q)
    return conn


def test_the_fixture_alone_has_no_finding(ingested):
    conn, _ = ingested
    assert found(conn) == ([], 0)


def test_the_caterpillar_shape_is_found(cat_shape):
    [f] = annual_figures_in_quarterly_filings(cat_shape, TEST_CIK, LATE).findings
    assert (f.ticker, f.canonical_name, f.xbrl_concept) == ("TST", "amortization_intangibles", TAG)
    assert (f.fiscal_year, f.period_start, f.period_end, f.value) == (
        2010,
        "2010-01-01",
        "2010-12-31",
        15e6,
    )
    assert (f.accession_no, f.filed_at, f.form) == Q1_2011_10Q
    assert [(a.value, a.accession_no, a.filed_at) for a in f.annual_figures] == [
        (76e6, *FY2010_10K[:2])
    ]


def test_every_later_10k_figure_is_listed_oldest_first(cat_shape):
    add(cat_shape, 76e6, FY2011_10K)
    [f] = annual_figures_in_quarterly_filings(cat_shape, TEST_CIK, LATE).findings
    assert [a.accession_no for a in f.annual_figures] == [FY2010_10K[0], FY2011_10K[0]]


@pytest.mark.parametrize("value", [76e6, 68.4e6, 38e6, 152e6])
def test_a_repeat_or_a_figure_within_half_to_twice_is_not_found(ingested, value):
    conn, _ = ingested
    add(conn, 76e6, FY2010_10K)
    add(conn, value, Q1_2011_10Q)
    assert found(conn) == ([], 0)


@pytest.mark.parametrize("value", [37.9e6, 152.1e6])
def test_just_outside_half_or_twice_is_found(ingested, value):
    conn, _ = ingested
    add(conn, 76e6, FY2010_10K)
    add(conn, value, Q1_2011_10Q)
    assert found(conn) == ([(2010, value, Q1_2011_10Q[0])], 0)


def test_one_10k_figure_near_it_clears_it(cat_shape):
    add(cat_shape, 16e6, FY2011_10K)  # a later 10-K restates the year near the 10-Q's figure
    assert found(cat_shape) == ([], 0)


def test_a_figure_of_the_other_sign_is_left_to_the_sign_check(ingested):
    conn, _ = ingested
    add(conn, 76e6, FY2010_10K)
    add(conn, -15e6, Q1_2011_10Q)
    assert found(conn) == ([], 0)


def test_zero_is_never_found(ingested):
    conn, _ = ingested
    add(conn, 76e6, FY2010_10K)
    add(conn, 0, Q1_2011_10Q)
    assert found(conn) == ([], 0)


def test_without_a_10k_it_is_counted_not_listed(ingested):
    conn, _ = ingested
    add(conn, 15e6, Q1_2011_10Q)
    assert found(conn) == ([], 1)
    add(conn, 76e6, FY2011_10K)
    assert found(conn) == ([(2010, 15e6, Q1_2011_10Q[0])], 0)


def test_point_in_time(cat_shape):
    assert found(cat_shape, date(2011, 5, 8)) == ([], 0)  # the 10-Q is not filed yet
    assert found(cat_shape, date(2011, 5, 9)) == ([(2010, 15e6, Q1_2011_10Q[0])], 0)


def test_a_10k_filed_after_the_date_is_not_compared(ingested):
    conn, _ = ingested
    add(conn, 15e6, Q1_2011_10Q)
    add(conn, 76e6, FY2011_10K)
    assert found(conn, date(2011, 6, 1)) == ([], 1)


def test_another_tag_of_the_item_is_not_compared(ingested):
    conn, _ = ingested
    add(conn, 76e6, FY2010_10K, tag="us-gaap:Revenues")
    add(conn, 15e6, Q1_2011_10Q, tag="us-gaap:SalesRevenueNet")
    assert found(conn) == ([], 1)


def test_a_quarter_in_a_10q_is_not_read(ingested):
    conn, _ = ingested
    add(conn, 76e6, FY2010_10K)
    conn.execute(
        "INSERT INTO financial_facts (cik, xbrl_concept, period_start, period_end, fiscal_year, "
        "fiscal_period, value, unit, form, accession_no, filed_at) "
        "VALUES (?, ?, '2010-01-01', '2010-03-31', 2010, 'Q1', 15e6, 'USD', '10-Q', ?, ?)",
        (TEST_CIK, TAG, *Q1_2011_10Q[:2]),
    )
    assert found(conn) == ([], 0)


def test_a_figure_near_the_10k_is_listed_but_not_far(ingested):
    conn, _ = ingested
    add(conn, 76e6, FY2010_10K)
    add(conn, 76e6, Q1_2011_10Q)
    [f] = annual_figures_in_quarterly_filings(conn, TEST_CIK, LATE).figures
    assert (f.value, f.far) == (76e6, False)


def test_another_unit_is_read_and_compared_in_its_own_unit(ingested):
    conn, _ = ingested
    tag = "us-gaap:WeightedAverageNumberOfDilutedSharesOutstanding"
    add(conn, 1000.0, FY2010_10K, tag=tag, unit="shares")
    add(conn, 300.0, Q1_2011_10Q, tag=tag, unit="shares")
    add(conn, 1e9, FY2010_10K, tag=tag)  # the same tag in another unit is not compared
    [f] = annual_figures_in_quarterly_filings(conn, TEST_CIK, LATE).figures
    assert (f.unit, f.far, [a.value for a in f.annual_figures]) == ("shares", True, [1000.0])


def test_the_quality_report_lists_it(cat_shape):
    add(cat_shape, 76e6, FY2011_10K)
    report = build_report(cat_shape, "TST", as_of=LATE, known_gaps=[])
    text = report.to_markdown()
    assert "- Annual figures in quarterly filings: 1, far from the 10-Ks: 1 (informational" in text
    assert "## Annual figures in quarterly filings" in text
    assert (
        "- **Far** **amortization_intangibles** FY2010: 15M (AmortizationOfIntangibleAssets, "
        "2010-01-01 to 2010-12-31) in the 10-Q filed 2011-05-09 ([0000000123-11-000002]"
        "(https://www.sec.gov/Archives/edgar/data/123/000000012311000002/)); the 10-Ks give 76M "
        "(0000000123-11-000001, filed 2011-02-22; the 10-Q's is 0.20 of it); 76M "
        "(0000000123-12-000001, filed 2012-02-21; the 10-Q's is 0.20 of it)"
    ) in text


def test_the_quality_report_prints_another_unit_as_is(ingested):
    conn, _ = ingested
    tag = "us-gaap:WeightedAverageNumberOfDilutedSharesOutstanding"
    add(conn, 1000.0, FY2010_10K, tag=tag, unit="shares")
    add(conn, 300.0, Q1_2011_10Q, tag=tag, unit="shares")
    text = build_report(conn, "TST", as_of=LATE, known_gaps=[]).to_markdown()
    assert "FY2010: 300 shares (WeightedAverageNumberOfDilutedSharesOutstanding" in text
    assert (
        "the 10-Ks give 1,000 shares (0000000123-11-000001, filed 2011-02-22; the 10-Q's is 0.30"
        in text
    )


def test_the_quality_report_lists_one_with_no_10k(ingested):
    conn, _ = ingested
    add(conn, 15e6, Q1_2011_10Q)
    text = build_report(conn, "TST", as_of=LATE, known_gaps=[]).to_markdown()
    assert "- Annual figures in quarterly filings: 1, far from the 10-Ks: 0" in text
    assert "in the 10-Q filed 2011-05-09" in text and "no 10-K gives the year yet" in text
    assert "- **Far**" not in text


def test_the_quality_report_says_none(ingested):
    conn, _ = ingested
    text = build_report(conn, "TST", as_of=LATE, known_gaps=[]).to_markdown()
    assert "- Annual figures in quarterly filings: 0, far from the 10-Ks: 0" in text
    section = text.split("## Annual figures in quarterly filings", 1)[1]
    assert section.rstrip().endswith("None.")
