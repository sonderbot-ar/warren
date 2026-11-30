"""A quarterly filing's full-year flow figure is left out of every read (backlog #648).

Test Corp's fixture gives FY2024 revenue of 460 in its FY2024 10-K (filed 2025-02-15), Q1 to Q3
in its 10-Qs, and Q4 as 460 less the nine months. Each test adds a 10-Q fact by hand in the shape
of Caterpillar's Q1 2011 10-Q: a figure dated over the whole fiscal year, here on the 10-K's own
dates and filed after it, so before #648 it was the newest version of the year.
"""

from datetime import date

import pytest

from domains.fundamentals.facts import (
    get_facts,
    get_reported_facts,
    skipped_quarterly_annuals,
)
from tests.fundamentals.conftest import TEST_CIK

Q1_2025_10Q = ("0000000123-25-000010", "2025-05-01", "10-Q")
LATE = date(2025, 6, 1)


def fy2024(conn, name):
    """The FY2024 10-K's row for an item: its tag, dates and value."""
    return conn.execute(
        "SELECT f.xbrl_concept, f.period_start, f.period_end, f.value FROM financial_facts f "
        "JOIN concepts c USING (xbrl_concept) WHERE f.cik = ? AND c.canonical_name = ? "
        "AND f.fiscal_year = 2024 AND f.fiscal_period = 'FY' AND f.form = '10-K' "
        "ORDER BY f.filed_at, c.priority LIMIT 1",
        (TEST_CIK, name),
    ).fetchone()


def add(conn, name, value, filing=Q1_2025_10Q, start=None, end=None, period="FY"):
    """A fact on the item's FY2024 tag, by default on the 10-K's own dates."""
    concept, k_start, k_end, _ = fy2024(conn, name)
    accession, filed_at, form = filing
    conn.execute(
        "INSERT INTO financial_facts (cik, xbrl_concept, period_start, period_end, fiscal_year, "
        "fiscal_period, value, unit, form, accession_no, filed_at) "
        "VALUES (?, ?, ?, ?, 2024, ?, ?, 'USD', ?, ?, ?)",
        (
            TEST_CIK,
            concept,
            k_start if start is None else start,
            k_end if end is None else end,
            period,
            value,
            form,
            accession,
            filed_at,
        ),
    )


def annual(conn, name, as_of=LATE, mode="latest"):
    facts = get_facts(conn, TEST_CIK, [name], as_of, mode, frequency="annual")
    return {f.fiscal_year: f.value for f in facts}


def quarters(conn, name, as_of=LATE, mode="latest"):
    facts = get_facts(conn, TEST_CIK, [name], as_of, mode, frequency="quarterly")
    return {f.fiscal_period: f.value for f in facts if f.fiscal_year == 2024}


def reported(conn, name, as_of=LATE, mode="latest"):
    facts = get_reported_facts(conn, TEST_CIK, [name], as_of, mode)
    return sorted((str(f.period_start), str(f.period_end), f.value, f.accession_no) for f in facts)


@pytest.fixture
def before(ingested):
    """Every read of revenue before the 10-Q fact is added."""
    conn, _ = ingested
    return {
        (mode, view): read(conn, "revenue", mode=mode)
        for mode in ("latest", "first_reported")
        for view, read in (("annual", annual), ("quarterly", quarters), ("reported", reported))
    }


@pytest.mark.parametrize("mode", ["latest", "first_reported"])
@pytest.mark.parametrize("view", ["annual", "quarterly", "reported"])
def test_a_10q_year_on_the_10k_dates_changes_no_read(ingested, before, mode, view):
    conn, _ = ingested
    add(conn, "revenue", 15)
    read = {"annual": annual, "quarterly": quarters, "reported": reported}[view]
    assert read(conn, "revenue", mode=mode) == before[(mode, view)]


def test_the_newest_version_of_the_year_is_still_the_10ks(ingested):
    conn, _ = ingested
    assert annual(conn, "revenue")[2024] == 460
    add(conn, "revenue", 15)
    assert annual(conn, "revenue")[2024] == 460
    assert quarters(conn, "revenue")["Q4"] == 130  # 460 - 330, not 15 - 330


def test_a_10q_year_on_its_own_dates_adds_no_period(ingested, before):
    conn, _ = ingested
    add(conn, "revenue", 15, start="2024-01-02")  # a day off the 10-K's dates: a period of its own
    assert reported(conn, "revenue") == before[("latest", "reported")]
    first = reported(conn, "revenue", mode="first_reported")
    assert first == before[("first_reported", "reported")]


def test_a_period_only_a_10q_gave_first_reads_the_later_10k(ingested):
    """Caterpillar's case: a 10-Q gives a period of its own dates; a later 10-K gives the same
    dates. The as-filed read's first version of that period is the 10-K's, not the 10-Q's."""
    conn, _ = ingested
    add(conn, "revenue", 15, start="2024-01-02")
    add(
        conn,
        "revenue",
        460,
        filing=("0000000123-26-000001", "2026-02-15", "10-K"),
        start="2024-01-02",
    )
    rows = [
        r for r in reported(conn, "revenue", "2026-03-01", "first_reported") if r[0] == "2024-01-02"
    ]
    assert rows == [("2024-01-02", "2024-12-31", 460, "0000000123-26-000001")]
    assert [r for r in reported(conn, "revenue", LATE) if r[0] == "2024-01-02"] == []


@pytest.mark.parametrize("mode", ["latest", "first_reported"])
@pytest.mark.parametrize("view", ["annual", "quarterly", "reported"])
def test_a_10q_amendment_is_left_out_too(ingested, before, mode, view):
    conn, _ = ingested
    add(conn, "revenue", 15, filing=("0000000123-25-000011", "2025-05-20", "10-Q/A"))
    read = {"annual": annual, "quarterly": quarters, "reported": reported}[view]
    assert read(conn, "revenue", mode=mode) == before[(mode, view)]


def test_an_unplaced_10q_year_is_kept_until_a_reingest_labels_it(ingested, before):
    """Backlog #655: the rule follows the label. A 10-Q twelve-month fact whose end Warren
    cannot place (`fiscal_year` and `fiscal_period` NULL) is kept: the annual and quarterly reads,
    which read by label, never see it, and the as-filed read lists it as a period of its own.
    When a re-ingest labels it FY (as `ingest.py` rewrites labels), it is left out of every read
    with no code change."""
    conn, _ = ingested
    add(conn, "revenue", 15, start="2024-01-02", end="2024-12-30", period=None)
    conn.execute("UPDATE financial_facts SET fiscal_year = NULL WHERE accession_no = ?",
                 (Q1_2025_10Q[0],))  # fmt: skip
    assert skipped_quarterly_annuals(conn, TEST_CIK, ["revenue"], LATE) == []
    assert annual(conn, "revenue") == before[("latest", "annual")]
    assert quarters(conn, "revenue") == before[("latest", "quarterly")]
    unplaced = ("2024-01-02", "2024-12-30", 15, Q1_2025_10Q[0])
    assert reported(conn, "revenue") == sorted([*before[("latest", "reported")], unplaced])

    conn.execute("UPDATE financial_facts SET fiscal_year = 2024, fiscal_period = 'FY' "
                 "WHERE accession_no = ?", (Q1_2025_10Q[0],))  # fmt: skip
    [fact] = skipped_quarterly_annuals(conn, TEST_CIK, ["revenue"], LATE)
    assert (fact.value, fact.accession_no) == (15, Q1_2025_10Q[0])
    for mode in ("latest", "first_reported"):
        assert reported(conn, "revenue", mode=mode) == before[(mode, "reported")]


def test_a_10k_amendment_is_still_read(ingested):
    conn, _ = ingested
    add(conn, "revenue", 470, filing=("0000000123-25-000012", "2025-05-20", "10-K/A"))
    assert annual(conn, "revenue")[2024] == 470
    assert skipped_quarterly_annuals(conn, TEST_CIK, ["revenue"], LATE) == []


def test_a_10q_quarter_and_year_to_date_are_still_read(ingested):
    conn, _ = ingested
    q = quarters(conn, "revenue", as_of="2025-03-01")
    assert {p: q[p] for p in ("Q1", "Q2", "Q3")} == {"Q1": 100, "Q2": 110, "Q3": 120}


def test_a_10q_year_end_balance_is_still_read(ingested):
    """A 10-Q's balance sheet gives the last year end as its comparative: only flows go."""
    conn, _ = ingested
    concept, _, end, value = fy2024(conn, "cash")
    conn.execute(
        "DELETE FROM financial_facts WHERE cik = ? AND xbrl_concept = ? AND period_end = ?",
        (TEST_CIK, concept, end),
    )
    accession, filed_at, form = Q1_2025_10Q
    conn.execute(
        "INSERT INTO financial_facts (cik, xbrl_concept, period_start, period_end, fiscal_year, "
        "fiscal_period, value, unit, form, accession_no, filed_at) "
        "VALUES (?, ?, NULL, ?, 2024, 'FY', ?, 'USD', ?, ?, ?)",
        (TEST_CIK, concept, end, value, form, accession, filed_at),
    )
    assert annual(conn, "cash")[2024] == value


def test_the_left_out_figure_is_listed_once_filed(ingested):
    conn, _ = ingested
    add(conn, "revenue", 15)
    assert skipped_quarterly_annuals(conn, TEST_CIK, ["revenue"], "2025-04-30") == []
    [fact] = skipped_quarterly_annuals(conn, TEST_CIK, ["revenue"], LATE)
    assert (fact.canonical_name, fact.fiscal_year, fact.fiscal_period, fact.value) == (
        "revenue",
        2024,
        "FY",
        15,
    )
    assert (fact.accession_no, fact.filed_at) == (Q1_2025_10Q[0], date(2025, 5, 1))


def test_the_fixture_alone_has_nothing_left_out(ingested):
    conn, _ = ingested
    names = [r[0] for r in conn.execute("SELECT DISTINCT canonical_name FROM concepts")]
    assert skipped_quarterly_annuals(conn, TEST_CIK, names, LATE) == []
