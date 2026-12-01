"""A shorter period larger than the longer period it sits in, inside one filing (backlog #649).

Test Corp's ingested fixture has no such pair. Each test adds facts by hand to one 10-Q (a third
quarter and its nine months) or one 10-K (a year and a quarter it gives), in the shape DQC_0108
checks: same tag and unit, the shorter period inside the longer, the shorter's figure larger.
"""

from datetime import date

from domains.fundamentals.nested_periods import NON_NEGATIVE_ITEMS, nested_period_clashes
from domains.fundamentals.quality import build_report
from tests.fundamentals.conftest import TEST_CIK

REVENUE = "us-gaap:Revenues"
Q3_10Q = ("0000000123-11-000003", "2011-11-01", "10-Q")
FY_10K = ("0000000123-12-000001", "2012-02-21", "10-K")
OTHER_10Q = ("0000000123-11-000004", "2011-11-02", "10-Q")
LATE = date(2026, 1, 1)
NINE_MONTHS = ("2011-01-01", "2011-09-30", "M9")
Q3 = ("2011-07-01", "2011-09-30", "Q3")
H1 = ("2011-01-01", "2011-06-30", "H1")
YEAR = ("2011-01-01", "2011-12-31", "FY")


def add(conn, value, filing, period, tag=REVENUE, unit="USD"):
    accession, filed_at, form = filing
    start, end, fiscal_period = period
    conn.execute(
        "INSERT INTO financial_facts (cik, xbrl_concept, period_start, period_end, fiscal_year, "
        "fiscal_period, value, unit, form, accession_no, filed_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (TEST_CIK, tag, start, end, 2011, fiscal_period, value, unit, form, accession, filed_at),
    )


def found(conn, as_of=LATE):
    return [
        (c.accession_no, c.shorter.start, c.shorter.end, c.longer.start, c.longer.end)
        for c in nested_period_clashes(conn, TEST_CIK, as_of)
    ]


def test_the_fixture_alone_has_no_clash(ingested):
    conn, _ = ingested
    assert found(conn) == []


def test_a_quarter_larger_than_its_nine_months_is_found(ingested):
    conn, _ = ingested
    add(conn, 300e6, Q3_10Q, Q3)
    add(conn, 250e6, Q3_10Q, NINE_MONTHS)
    [c] = nested_period_clashes(conn, TEST_CIK, LATE)
    assert (c.ticker, c.canonical_name, c.xbrl_concept, c.unit) == (
        "TST",
        "revenue",
        REVENUE,
        "USD",
    )
    assert (c.accession_no, c.filed_at, c.form) == Q3_10Q
    assert (c.shorter.start, c.shorter.end, c.shorter.fiscal_period, c.shorter.value) == (
        "2011-07-01",
        "2011-09-30",
        "Q3",
        300e6,
    )
    assert (c.longer.start, c.longer.end, c.longer.fiscal_period, c.longer.value) == (
        "2011-01-01",
        "2011-09-30",
        "M9",
        250e6,
    )
    assert c.multiple == 1.2


def test_a_year_smaller_than_a_quarter_in_a_10k_is_found(ingested):
    conn, _ = ingested
    add(conn, 300e6, FY_10K, Q3)
    add(conn, 200e6, FY_10K, YEAR)
    assert found(conn) == [(FY_10K[0], "2011-07-01", "2011-09-30", "2011-01-01", "2011-12-31")]


def test_every_pair_is_listed(ingested):
    conn, _ = ingested
    add(conn, 300e6, FY_10K, Q3)
    add(conn, 250e6, FY_10K, NINE_MONTHS)
    add(conn, 200e6, FY_10K, YEAR)
    assert found(conn) == [
        (FY_10K[0], *Q3[:2], *NINE_MONTHS[:2]),
        (FY_10K[0], *NINE_MONTHS[:2], *YEAR[:2]),
        (FY_10K[0], *Q3[:2], *YEAR[:2]),
    ]


def test_equal_or_smaller_figures_are_not_found(ingested):
    conn, _ = ingested
    add(conn, 250e6, Q3_10Q, Q3)
    add(conn, 250e6, Q3_10Q, NINE_MONTHS)
    add(conn, 100e6, FY_10K, Q3)
    add(conn, 400e6, FY_10K, YEAR)
    assert found(conn) == []


def test_two_filings_are_not_compared(ingested):
    conn, _ = ingested
    add(conn, 300e6, Q3_10Q, Q3)
    add(conn, 250e6, OTHER_10Q, NINE_MONTHS)
    assert found(conn) == []


def test_another_tag_or_unit_is_not_compared(ingested):
    conn, _ = ingested
    add(conn, 300e6, Q3_10Q, Q3)
    add(conn, 250e6, Q3_10Q, NINE_MONTHS, tag="us-gaap:SalesRevenueNet")
    add(conn, 250e6, Q3_10Q, NINE_MONTHS, unit="EUR")
    assert found(conn) == []


def test_a_period_not_inside_is_not_compared(ingested):
    conn, _ = ingested
    add(conn, 300e6, Q3_10Q, Q3)
    add(conn, 250e6, Q3_10Q, H1)  # the third quarter lies after the half year, not inside
    assert found(conn) == []


def test_items_that_can_be_negative_or_averages_are_not_compared(ingested):
    conn, _ = ingested
    for tag in (
        "us-gaap:OperatingIncomeLoss",
        "us-gaap:WeightedAverageNumberOfDilutedSharesOutstanding",
    ):
        add(conn, 300e6, Q3_10Q, Q3, tag=tag)
        add(conn, 250e6, Q3_10Q, NINE_MONTHS, tag=tag)
    assert found(conn) == []
    assert "operating_income" not in NON_NEGATIVE_ITEMS
    assert "diluted_shares" not in NON_NEGATIVE_ITEMS


def test_a_negative_figure_on_one_side_only_is_not_compared(ingested):
    conn, _ = ingested
    add(conn, 300e6, Q3_10Q, Q3)
    add(conn, -250e6, Q3_10Q, NINE_MONTHS)
    add(conn, -300e6, FY_10K, Q3)
    add(conn, 250e6, FY_10K, YEAR)
    add(conn, -300e6, OTHER_10Q, Q3)
    add(conn, 0.0, OTHER_10Q, NINE_MONTHS)
    assert found(conn) == []


def test_a_zero_quarter_inside_a_negative_period_is_not_compared(ingested):
    """Zero inside a negative figure gives no clash (backlog #653 item 4). It is a mixed pair, left
    to #280; a zero could never be larger in size anyway, so this pins the result, and the
    negative-inside-zero test above is what guards the skip. A negative zero reads as zero."""
    conn, _ = ingested
    add(conn, 0.0, Q3_10Q, Q3)
    add(conn, -250e6, Q3_10Q, NINE_MONTHS)
    add(conn, -0.0, FY_10K, Q3)
    add(conn, -250e6, FY_10K, YEAR)
    assert found(conn) == []


def test_two_negative_figures_that_nest_by_size_are_not_found(ingested):
    """Caterpillar's flipped 10-Q/A shape: Q2 -10,036M inside H1 -18,645M (backlog #653)."""
    conn, _ = ingested
    add(conn, -10_036e6, Q3_10Q, Q3)
    add(conn, -18_645e6, Q3_10Q, NINE_MONTHS)
    add(conn, -300e6, FY_10K, Q3)
    add(conn, -300e6, FY_10K, YEAR)  # equal in size: not larger
    assert found(conn) == []


def test_two_negative_figures_compared_by_size(ingested):
    conn, _ = ingested
    add(conn, -300e6, Q3_10Q, Q3)
    add(conn, -250e6, Q3_10Q, NINE_MONTHS)
    [c] = nested_period_clashes(conn, TEST_CIK, LATE)
    assert (c.shorter.value, c.longer.value) == (-300e6, -250e6)
    assert c.both_negative
    assert c.multiple == 1.2


def test_a_clash_with_positive_figures_is_not_both_negative(ingested):
    conn, _ = ingested
    add(conn, 300e6, Q3_10Q, Q3)
    add(conn, 250e6, Q3_10Q, NINE_MONTHS)
    [c] = nested_period_clashes(conn, TEST_CIK, LATE)
    assert not c.both_negative


def test_a_filing_after_the_date_is_not_read(ingested):
    conn, _ = ingested
    add(conn, 300e6, Q3_10Q, Q3)
    add(conn, 250e6, Q3_10Q, NINE_MONTHS)
    assert found(conn, as_of="2011-10-31") == []
    assert len(found(conn, as_of="2011-11-01")) == 1


def test_every_item_on_the_list_is_a_mapped_duration_item(ingested):
    conn, _ = ingested
    rows = conn.execute(
        "SELECT DISTINCT canonical_name FROM concepts WHERE period_type = 'duration'"
    ).fetchall()
    assert set(NON_NEGATIVE_ITEMS) <= {r[0] for r in rows}


def test_the_quality_report_lists_it(ingested):
    conn, _ = ingested
    add(conn, 300e6, Q3_10Q, Q3)
    add(conn, 250e6, Q3_10Q, NINE_MONTHS)
    text = build_report(conn, "TST", as_of=LATE, known_gaps=[]).to_markdown()
    assert (
        "- Shorter periods larger than the longer period they sit in, inside one filing: 1 "
        "(informational" in text
    )
    assert "## Shorter periods larger than the longer period they sit in, inside one filing" in text
    assert (
        "- **revenue** (Revenues) in the 10-Q filed 2011-11-01 ([0000000123-11-000003]"
        "(https://www.sec.gov/Archives/edgar/data/123/000000012311000003/)): 300M for "
        "2011-07-01 to 2011-09-30 (FY2011 Q3), larger than 250M for 2011-01-01 to 2011-09-30 "
        "(FY2011 M9) (1.20 times it)"
    ) in text


def test_the_quality_report_names_two_negative_figures(ingested):
    conn, _ = ingested
    add(conn, -300e6, Q3_10Q, Q3)
    add(conn, -250e6, Q3_10Q, NINE_MONTHS)
    text = build_report(conn, "TST", as_of=LATE, known_gaps=[]).to_markdown()
    assert (
        "-300M for 2011-07-01 to 2011-09-30 (FY2011 Q3), larger in size than -250M for "
        "2011-01-01 to 2011-09-30 (FY2011 M9) (1.20 times it, both negative as filed)"
    ) in text


def test_the_quality_report_shows_a_small_excess_in_full(ingested):
    conn, _ = ingested
    add(conn, 250_000_004.0, Q3_10Q, Q3)
    add(conn, 250_000_000.0, Q3_10Q, NINE_MONTHS)
    text = build_report(conn, "TST", as_of=LATE, known_gaps=[]).to_markdown()
    assert "250,000,004 USD for 2011-07-01" in text and "than 250,000,000 USD for" in text


def test_the_quality_report_says_none(ingested):
    conn, _ = ingested
    text = build_report(conn, "TST", as_of=LATE, known_gaps=[]).to_markdown()
    assert "inside one filing: 0 (informational" in text
    section = text.split("## Shorter periods larger than the longer period they sit in", 1)[1]
    assert section.rstrip().endswith("None.")


def test_the_quality_report_shows_a_small_negative_excess_in_full(ingested):
    """Two negative figures that round to the same millions print in full dollars, signs as
    filed (backlog #653 item 5)."""
    conn, _ = ingested
    add(conn, -250_000_004.0, Q3_10Q, Q3)
    add(conn, -250_000_000.0, Q3_10Q, NINE_MONTHS)
    text = build_report(conn, "TST", as_of=LATE, known_gaps=[]).to_markdown()
    assert (
        "-250,000,004 USD for 2011-07-01 to 2011-09-30 (FY2011 Q3), larger in size than "
        "-250,000,000 USD for 2011-01-01 to 2011-09-30 (FY2011 M9) (1.00 times it, both "
        "negative as filed)"
    ) in text
