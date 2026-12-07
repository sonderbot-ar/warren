"""Filings whose stored facts have no filing label (backlog #765 item 2): the same-day order
reads `filing_labels`, so a filing ingest no longer labels is listed, never changed."""

from datetime import date

from domains.fundamentals.facts import UnlabelledFiling, filings_without_label
from tests.fundamentals.conftest import TEST_CIK

ACCN = "0000000123-27-000042"


def add(conn, accession, form="10-K", filed_at="2027-05-03", end="2026-12-31", n=1):
    for i in range(n):
        conn.execute(
            "INSERT INTO financial_facts (cik, xbrl_concept, period_start, period_end, "
            "fiscal_year, fiscal_period, value, unit, form, accession_no, filed_at) "
            "VALUES (?, 'us-gaap:Revenues', ?, ?, 2026, 'FY', ?, 'USD', ?, ?, ?)",
            (TEST_CIK, f"{int(end[:4]) - 1 - i}-01-01", end, 1.0 + i, form, accession, filed_at),
        )


def test_the_fixture_company_has_none(ingested):
    conn, _ = ingested
    assert filings_without_label(conn, TEST_CIK) == []


def test_a_filing_with_facts_and_no_label_is_listed_point_in_time(ingested):
    conn, _ = ingested
    add(conn, ACCN, n=3)
    expected = UnlabelledFiling(ACCN, "10-K", "2027-05-03", 3, False, False)
    assert filings_without_label(conn, TEST_CIK) == [expected]
    assert filings_without_label(conn, TEST_CIK, "2027-05-03") == [expected]
    assert filings_without_label(conn, TEST_CIK, date(2027, 5, 2)) == []


def test_another_companys_label_does_not_count(ingested):
    conn, _ = ingested
    add(conn, ACCN)
    conn.execute(
        "INSERT INTO companies (cik, ticker, name) VALUES ('0000000999', 'OTH', 'Other Corp')"
    )
    conn.execute(
        "INSERT INTO filing_labels (cik, accession_no, form, filed_at) "
        "VALUES ('0000000999', ?, '10-K', '2027-05-03')",
        (ACCN,),
    )
    assert [f.accession_no for f in filings_without_label(conn, TEST_CIK)] == [ACCN]
    assert filings_without_label(conn, "0000000999") == []


def test_ordered_by_date_then_accession(ingested):
    conn, _ = ingested
    later, low, high = "0000000123-27-000001", "0000000123-27-000002", "0000000123-27-000003"
    add(conn, later, filed_at="2027-06-01")
    add(conn, high, filed_at="2027-05-03")
    add(conn, low, filed_at="2027-05-03")
    listed = filings_without_label(conn, TEST_CIK)
    assert [f.accession_no for f in listed] == [low, high, later]
    # two unlabelled filings on one day share it; the later one is alone on its day
    assert [f.shares_a_day for f in listed] == [True, True, False]


def test_a_day_shared_with_a_labelled_filing(ingested):
    conn, _ = ingested
    day = conn.execute("SELECT filed_at FROM filing_labels LIMIT 1").fetchone()[0]
    add(conn, ACCN, form="10-K/A", filed_at=day, end=f"{int(day[:4]) - 1}-12-31")
    (listed,) = filings_without_label(conn, TEST_CIK)
    assert listed.shares_a_day
    # and still on the as-of date of that day
    assert filings_without_label(conn, TEST_CIK, day)[0].shares_a_day


def test_after_cut_compares_the_filing_date_with_the_cut(ingested):
    conn, _ = ingested
    add(conn, ACCN, filed_at="2026-08-03", end="2025-12-31")
    assert filings_without_label(conn, TEST_CIK, cut=date(2026, 8, 3))[0].after_cut
    assert not filings_without_label(conn, TEST_CIK, cut=date(2026, 8, 4))[0].after_cut
    assert not filings_without_label(conn, TEST_CIK)[0].after_cut


def test_two_forms_on_one_accession_are_two_rows(ingested):
    conn, _ = ingested
    add(conn, ACCN, form="10-K")
    add(conn, ACCN, form="10-K/A", end="2025-12-31")
    assert [(f.form, f.facts) for f in filings_without_label(conn, TEST_CIK)] == [
        ("10-K", 1),
        ("10-K/A", 1),
    ]


def test_the_line_names_the_cut_and_a_shared_day():
    from domains.fundamentals.facts import unlabelled_text

    f = UnlabelledFiling(ACCN, "10-Q", "2026-08-03", 5, True, True)
    assert unlabelled_text(f, date(2026, 8, 3)) == (
        "facts with no filing label (not in the company facts read today): "
        f"{ACCN} 10-Q filed 2026-08-03, 5 facts; filed on or after the history cut 2026-08-03, "
        "so the predecessor's own filing, not read; shares its day with another filing"
    )
