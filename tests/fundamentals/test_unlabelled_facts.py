"""Filings whose stored facts have no filing label (backlog #765 item 2): the same-day order
reads `filing_labels`, so a filing ingest no longer labels is listed, never changed."""

import copy
from datetime import date

from domains.fundamentals.facts import UnlabelledFiling, filings_without_label
from domains.fundamentals.ingest import ingest_company
from tests.fundamentals.conftest import TEST_CIK, FakeEdgar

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
    conn, result = ingested
    assert filings_without_label(conn, TEST_CIK) == []
    assert result.filings_without_label == []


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
        "so the predecessor's own filing, which this ingest left out (its figures stay stored and "
        "read); shares its day with another filing"
    )


def _without(fake: FakeEdgar, accession: str) -> FakeEdgar:
    """The fixture company's document with every row of one filing taken out."""
    trimmed = FakeEdgar()
    trimmed.facts = copy.deepcopy(fake.facts)
    for concepts in trimmed.facts["facts"].values():
        for concept in concepts.values():
            for unit, rows in concept["units"].items():
                concept["units"][unit] = [r for r in rows if r.get("accn") != accession]
    return trimmed


def _a_stored_filing(conn) -> tuple[str, str, str, int]:
    return tuple(
        conn.execute(
            "SELECT accession_no, form, filed_at, COUNT(*) FROM financial_facts "
            "GROUP BY accession_no ORDER BY filed_at DESC, accession_no LIMIT 1"
        ).fetchone()
    )


def test_a_reingest_from_a_document_that_dropped_a_filing_lists_it(ingested):
    conn, _ = ingested
    accession, form, filed_at, n = _a_stored_filing(conn)
    result = ingest_company(conn, "TST", client=_without(FakeEdgar(), accession))
    (listed,) = result.filings_without_label
    assert (listed.accession_no, listed.form, listed.filed_at, listed.facts) == (
        accession,
        form,
        filed_at,
        n,
    )
    assert not listed.after_cut
    # its facts stay, as before: ingest only upserts facts
    stored = conn.execute(
        "SELECT COUNT(*) FROM financial_facts WHERE accession_no = ?", (accession,)
    ).fetchone()[0]
    assert stored == n


def test_the_ingest_command_warns_and_still_exits_zero(ingested, monkeypatch, db_path, capsys):
    import domains.fundamentals.__main__ as cli
    from domains.fundamentals.universe import get_universe_company
    from shared_kernel.database import get_db_connection

    conn, _ = ingested
    conn.commit()
    accession, form, filed_at, n = _a_stored_filing(conn)
    monkeypatch.setattr(cli, "EdgarClient", lambda: _without(FakeEdgar(), accession))
    monkeypatch.setattr(cli, "get_db_connection", lambda: get_db_connection(db_path))
    company = get_universe_company("AAPL")
    monkeypatch.setattr(cli, "_companies", lambda args: [company])
    monkeypatch.setattr(
        cli, "ingest_company", lambda conn, ticker, **kw: ingest_company(conn, "TST", **kw)
    )
    assert cli.main(["ingest", "--ticker", "AAPL"]) == 0
    out = capsys.readouterr().out
    assert (
        "      warning, facts with no filing label (not in the company facts read today): "
        f"{accession} {form} filed {filed_at}, {n} facts\n"
    ) in out


# -- the quality report (Step 3) ---------------------------------------------------------------


def test_the_quality_report_says_none_on_the_fixture_company(ingested):
    from domains.fundamentals.quality import build_report

    conn, _ = ingested
    text = build_report(conn, "TST", as_of=date(2025, 3, 1), known_gaps=[]).to_markdown()
    assert "- Filings whose facts have no label: 0 (see below)" in text
    section = text.split("## Filings whose facts have no label\n", 1)[1]
    assert section.rstrip().endswith("None.")


def test_the_quality_report_lists_a_filing_point_in_time(ingested):
    from domains.fundamentals.quality import build_report

    conn, _ = ingested
    add(conn, ACCN, filed_at="2025-02-14", end="2024-12-31", n=2)
    report = build_report(conn, "TST", as_of=date(2025, 3, 1), known_gaps=[])
    text = report.to_markdown()
    assert "- Filings whose facts have no label: 1 (see below)" in text
    link = "https://www.sec.gov/Archives/edgar/data/123/000000012327000042/"
    assert (
        f"- [{ACCN}]({link}): facts with no filing label (not in the company facts read today): "
        f"{ACCN} 10-K filed 2025-02-14, 2 facts"
    ) in text
    early = build_report(conn, "TST", as_of=date(2025, 2, 13), known_gaps=[])
    assert early.unlabelled_filings == []
