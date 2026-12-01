from datetime import date, timedelta

import pytest

from domains.fundamentals.edgar_client import EdgarError
from domains.fundamentals.ingest import (
    CROWDED_OPENING_CONCEPTS,
    CROWDED_OPENING_SHARE,
    CalendarEntry,
    CrowdedOpening,
    _continuous_year_numbers,
    _primary_periods,
    build_filing_calendar,
    content_sha256,
    crowded_openings,
    ingest_company,
    is_opening_balance,
    label_collisions,
    label_fact,
    renumbered_entries,
    year_breaks,
)
from tests.fundamentals.conftest import TEST_CIK, FakeEdgar


def facts_for(conn, tag, end, start=None):
    return conn.execute(
        "SELECT value, fiscal_year, fiscal_period, accession_no FROM financial_facts "
        "WHERE xbrl_concept = ? AND period_end = ? AND COALESCE(period_start, '') = ? "
        "ORDER BY filed_at",
        (f"us-gaap:{tag}", end, start or ""),
    ).fetchall()


def test_filing_calendar_labels_each_filing_period():
    calendar = build_filing_calendar(FakeEdgar().facts)
    assert [(e.end.isoformat(), e.fiscal_year, e.quarter) for e in calendar] == [
        ("2023-12-31", 2023, 4),
        ("2024-03-31", 2024, 1),
        ("2024-06-30", 2024, 2),
        ("2024-09-30", 2024, 3),
        ("2024-12-31", 2024, 4),
        ("2025-12-31", 2025, 4),
    ]


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        ("2024-01-01", "2024-03-31", (2024, "Q1", None)),
        ("2024-01-01", "2024-06-30", (2024, "H1", None)),
        ("2024-01-01", "2024-09-30", (2024, "M9", None)),
        ("2024-01-01", "2024-12-31", (2024, "FY", None)),
        (None, "2024-06-30", (2024, "Q2", None)),
        (None, "2024-12-31", (2024, "FY", None)),
        ("2023-01-01", "2023-03-31", (2023, "Q1", None)),  # placed one year before 2024 Q1
        ("2025-11-01", "2025-12-31", (None, None, "odd_duration")),
        ("2023-07-01", "2024-06-30", (None, None, "non_ytd_duration")),  # trailing 12 months
    ],
)
def test_label_fact(start, end, expected):
    calendar = build_filing_calendar(FakeEdgar().facts)
    assert label_fact(calendar, start, end) == expected


def test_52_53_week_ends_within_tolerance_share_a_label():
    calendar = [CalendarEntry(end=date(2025, 9, 27), fiscal_year=2025, quarter=4)]
    assert label_fact(calendar, None, "2025-09-29") == (2025, "FY", None)
    assert label_fact(calendar, "2023-10-01", "2024-09-28") == (2024, "FY", None)


def test_comparative_gets_its_own_fiscal_year_not_the_filings(ingested):
    conn, _ = ingested
    # the FY2024 10-K reports FY2023 revenue with fy=2024 in the JSON
    rows = facts_for(conn, "Revenues", "2023-12-31", "2023-01-01")
    assert [(r["fiscal_year"], r["fiscal_period"]) for r in rows] == [(2023, "FY")]


def test_every_filing_version_is_kept(ingested):
    conn, _ = ingested
    rows = facts_for(conn, "Revenues", "2024-12-31", "2024-01-01")
    assert [r["value"] for r in rows] == [460.0, 455.0]  # original, then restated


def test_unmapped_tags_8k_facts_and_odd_durations_are_skipped(ingested):
    conn, result = ingested
    tags = {r[0] for r in conn.execute("SELECT DISTINCT xbrl_concept FROM financial_facts")}
    assert "us-gaap:SomethingElse" not in tags
    forms = {r[0] for r in conn.execute("SELECT DISTINCT form FROM financial_facts")}
    assert "8-K" not in forms
    assert result.skipped["form"] == 1
    assert result.skipped["odd_duration"] == 1


def test_reingest_adds_nothing(ingested):
    conn, first = ingested
    second = ingest_company(conn, "TST", client=FakeEdgar())
    assert first.facts_new == first.facts_kept > 0
    assert second.facts_new == 0
    assert second.facts_kept == first.facts_kept


def test_company_row_and_aliases(ingested):
    conn, _ = ingested
    row = conn.execute("SELECT * FROM companies WHERE cik = ?", (TEST_CIK,)).fetchone()
    assert row["ticker"] == "TST"
    assert row["aliases_json"] == '["Test Corp", "Test Holdings"]'


def test_financial_company_is_rejected(conn):
    with pytest.raises(EdgarError, match="outside the Phase 1 universe"):
        ingest_company(conn, "BNK", client=FakeEdgar(sic="6021"))


def test_fact_ending_after_its_filing_date_is_rejected(conn):
    edgar = FakeEdgar()
    cash = edgar.facts["facts"]["us-gaap"]["CashAndCashEquivalentsAtCarryingValue"]["units"]["USD"]
    bad = dict(cash[0], end="2025-06-30")  # filed 2024-02-15, so the period hasn't ended yet
    cash.append(bad)
    result = ingest_company(conn, "TST", client=edgar)
    assert result.skipped["future_period"] == 1
    assert not conn.execute("SELECT 1 FROM financial_facts WHERE period_end > filed_at").fetchone()


def test_each_ingest_records_what_data_and_concept_map_it_used(ingested):
    conn, first = ingested
    ingest_company(conn, "TST", client=FakeEdgar())
    runs = conn.execute("SELECT * FROM ingest_runs ORDER BY run_id").fetchall()
    assert len(runs) == 2
    assert runs[0]["companyfacts_sha256"] == runs[1]["companyfacts_sha256"]  # same content
    assert len(runs[0]["concept_map_sha256"]) == 64
    assert runs[0]["companyfacts_fetched_at"] == "2026-10-26T12:00:00Z"
    assert (runs[0]["facts_new"], runs[1]["facts_new"]) == (first.facts_new, 0)


def test_content_hash_ignores_key_order():
    assert content_sha256({"a": 1, "b": [1, 2]}) == content_sha256({"b": [1, 2], "a": 1})
    assert content_sha256({"a": 1}) != content_sha256({"a": 2})


def with_cover_shares(edgar):
    """Add cover-page shares outstanding to the Q1 2024 10-Q and the FY2024 10-K (and a 10-K/A)."""

    def cover(val, end, accn, form, filed, fy, fp):
        return {"end": end, "val": val, "accn": accn, "fy": fy, "fp": fp, "form": form,
                "filed": filed}  # fmt: skip

    edgar.facts["facts"]["dei"] = {
        "EntityCommonStockSharesOutstanding": {
            "units": {
                "shares": [
                    cover(
                        1000, "2024-04-20", "0000000123-24-000010", "10-Q", "2024-05-01", 2024, "Q1"
                    ),
                    cover(
                        990, "2025-02-01", "0000000123-25-000001", "10-K", "2025-02-15", 2024, "FY"
                    ),
                    cover(
                        985,
                        "2025-03-10",
                        "0000000123-25-000077",
                        "10-K/A",
                        "2025-03-20",
                        2024,
                        "FY",
                    ),
                ]
            }
        }
    }
    return edgar


def test_cover_page_shares_take_their_filings_fiscal_period(conn):
    ingest_company(conn, "TST", client=with_cover_shares(FakeEdgar()))
    rows = conn.execute(
        "SELECT period_end, fiscal_year, fiscal_period FROM financial_facts "
        "WHERE xbrl_concept = 'dei:EntityCommonStockSharesOutstanding' ORDER BY period_end"
    ).fetchall()
    assert [tuple(r) for r in rows] == [
        ("2024-04-20", 2024, "Q1"),  # a date between quarter ends, labelled by its filing
        ("2025-02-01", 2024, "FY"),
        ("2025-03-10", None, None),  # the 10-K/A has no other facts, so its period is unknown
    ]


def test_mid_quarter_balance_is_stored_without_a_label(conn):
    edgar = FakeEdgar()
    cash = edgar.facts["facts"]["us-gaap"]["CashAndCashEquivalentsAtCarryingValue"]["units"]["USD"]
    cash.append(dict(cash[-1], end="2025-05-15", val=1))  # filed 2026-02-15
    result = ingest_company(conn, "TST", client=edgar)
    assert result.unlabelled == 1
    row = conn.execute("SELECT fiscal_year FROM financial_facts WHERE period_end = '2025-05-15'")
    assert row.fetchone()[0] is None


# -- opening balances on the day a standard took effect (backlog #462) -------------------------


def test_a_balance_dated_the_day_after_a_month_end_period_end_is_an_opening_balance():
    calendar = [
        CalendarEntry(end=date(2018, 12, 31), fiscal_year=2018, quarter=4),
        CalendarEntry(end=date(2019, 3, 31), fiscal_year=2019, quarter=1),
    ]
    assert is_opening_balance(calendar, date(2019, 1, 1))  # ASC 842's adoption day
    assert is_opening_balance(calendar, date(2019, 4, 1))
    assert label_fact(calendar, None, "2019-01-01") == (None, None, None)
    # the period end itself, and a date two days after it, keep their labels
    assert not is_opening_balance(calendar, date(2018, 12, 31))
    assert label_fact(calendar, None, "2018-12-31") == (2018, "FY", None)
    assert label_fact(calendar, None, "2019-01-02") == (2018, "FY", None)
    # a duration ending on the first of a month is not a balance
    assert label_fact(calendar, "2018-01-02", "2019-01-01") == (2018, "FY", None)


def test_a_52_53_week_end_the_day_after_another_end_is_not_an_opening_balance():
    # a 52/53-week year ends on a weekday, not a month's last day: its next-day dates are not
    # read as opening balances (Apple's FY2025 ended 2025-09-27)
    calendar = [CalendarEntry(end=date(2025, 9, 27), fiscal_year=2025, quarter=4)]
    assert not is_opening_balance(calendar, date(2025, 9, 28))
    assert label_fact(calendar, None, "2025-09-28") == (2025, "FY", None)
    # the day before must be an end exactly: a first of the month within the tolerance of an end
    # (2025-10-01, four days after) is not an opening balance (gatekeeper, PR #672)
    assert not is_opening_balance(calendar, date(2025, 10, 1))
    # a first of the month that is a period end itself keeps its label: J&J's FY2011 ended
    # 2012-01-01, and its FY2010 on 2011-01-02
    calendar = [
        CalendarEntry(end=date(2011, 1, 2), fiscal_year=2010, quarter=4),
        CalendarEntry(end=date(2011, 10, 2), fiscal_year=2011, quarter=3),
        CalendarEntry(end=date(2012, 1, 1), fiscal_year=2011, quarter=4),
    ]
    assert not is_opening_balance(calendar, date(2012, 1, 1))
    assert label_fact(calendar, None, "2012-01-01") == (2011, "FY", None)
    # and a calendar whose own end is the last of a month, with the first of the next month in
    # it too, keeps both labels (the calendar decides, not the day)
    calendar = [
        CalendarEntry(end=date(2025, 10, 31), fiscal_year=2025, quarter=3),
        CalendarEntry(end=date(2025, 11, 1), fiscal_year=2025, quarter=4),
    ]
    assert not is_opening_balance(calendar, date(2025, 11, 1))


def test_an_opening_balance_is_stored_without_a_label_and_a_reingest_clears_an_old_one(conn):
    edgar = FakeEdgar()
    cash = edgar.facts["facts"]["us-gaap"]["CashAndCashEquivalentsAtCarryingValue"]["units"]["USD"]
    # a 10-Q filed after 2025-01-01 shows the balance on the first day of the year (the FY2024
    # year end is 2024-12-31 in the fake calendar)
    cash.append(dict(cash[-1], end="2025-01-01", val=7))
    result = ingest_company(conn, "TST", client=edgar)
    assert result.opening_balances == 1
    assert result.unlabelled == 1
    query = "SELECT fiscal_year, fiscal_period FROM financial_facts WHERE period_end = '2025-01-01'"
    assert tuple(conn.execute(query).fetchone()) == (None, None)
    # a row stored with the old label (FY2024) loses it on the next ingest
    conn.execute(
        "UPDATE financial_facts SET fiscal_year = 2024, fiscal_period = 'FY' "
        "WHERE period_end = '2025-01-01'"
    )
    ingest_company(conn, "TST", client=edgar)
    assert tuple(conn.execute(query).fetchone()) == (None, None)


# -- a company that changed how it numbers its fiscal years (backlog #306) ---------------------


def _walmart_like_calendar():
    """Year ends in January; filings up to January 2014 numbered a year by the year it started
    in, later ones by the year it ends in (Walmart: fy=2013, then fy=2015)."""
    return [
        CalendarEntry(date(2013, 1, 31), 2012, 4),
        CalendarEntry(date(2013, 4, 30), 2013, 1),
        CalendarEntry(date(2013, 10, 31), 2013, 3),
        CalendarEntry(date(2014, 1, 31), 2013, 4),
        CalendarEntry(date(2014, 4, 30), 2015, 1),
        CalendarEntry(date(2015, 1, 31), 2015, 4),
        CalendarEntry(date(2015, 4, 30), 2016, 1),
        CalendarEntry(date(2016, 1, 31), 2016, 4),
    ]


def test_older_years_take_the_newer_numbering_when_a_company_changes_it():
    fixed = _continuous_year_numbers(_walmart_like_calendar())
    assert [(e.end.isoformat(), e.fiscal_year, e.quarter) for e in fixed] == [
        ("2013-01-31", 2013, 4),
        ("2013-04-30", 2014, 1),
        ("2013-10-31", 2014, 3),
        ("2014-01-31", 2014, 4),
        ("2014-04-30", 2015, 1),
        ("2015-01-31", 2015, 4),
        ("2015-04-30", 2016, 1),
        ("2016-01-31", 2016, 4),
    ]
    # A comparative year and quarter in a later filing take the same label.
    assert label_fact(fixed, "2013-02-01", "2014-01-31") == (2014, "FY", None)
    assert label_fact(fixed, "2013-11-01", "2014-01-31") == (2014, "Q4", None)
    assert label_fact(fixed, "2012-02-01", "2012-04-30") == (2013, "Q1", None)


def test_consecutive_numbering_is_left_alone():
    calendar = build_filing_calendar(FakeEdgar().facts)
    assert _continuous_year_numbers(calendar) == calendar


def test_year_ends_more_than_a_year_apart_keep_their_gap():
    # A two-year hole: nothing says the numbering changed, so the labels stay as filed.
    calendar = [
        CalendarEntry(date(2008, 9, 27), 2008, 4),
        CalendarEntry(date(2010, 9, 25), 2010, 4),
        CalendarEntry(date(2011, 9, 24), 2011, 4),
    ]
    assert _continuous_year_numbers(calendar) == calendar


def test_a_shift_carries_across_a_gap_older_than_the_change():
    calendar = [
        CalendarEntry(date(2010, 1, 31), 2009, 4),
        CalendarEntry(date(2012, 1, 31), 2011, 4),  # two years later, same old numbering
        CalendarEntry(date(2013, 1, 31), 2013, 4),  # the change
        CalendarEntry(date(2014, 1, 31), 2014, 4),
    ]
    assert [e.fiscal_year for e in _continuous_year_numbers(calendar)] == [
        2010,
        2012,
        2013,
        2014,
    ]


def test_one_wrong_year_in_the_newest_filing_does_not_renumber_the_history():
    calendar = [
        CalendarEntry(date(2021, 12, 31), 2021, 4),
        CalendarEntry(date(2022, 12, 31), 2022, 4),
        CalendarEntry(date(2023, 12, 31), 2025, 4),  # a typo, held by no later year
    ]
    assert _continuous_year_numbers(calendar) == calendar


def test_one_wrong_year_in_a_middle_filing_moves_only_that_year():
    calendar = [
        CalendarEntry(date(2019 + i, 12, 31), fy, 4)
        for i, fy in enumerate([2019, 2020, 2021, 2025, 2023, 2024])
    ]
    assert [e.fiscal_year for e in _continuous_year_numbers(calendar)] == [
        2019,
        2020,
        2021,
        2022,
        2023,
        2024,
    ]


def test_a_numbering_that_moves_down_shifts_older_years_down():
    calendar = [
        CalendarEntry(date(2012, 12, 31), 2013, 4),
        CalendarEntry(date(2013, 12, 31), 2014, 4),
        CalendarEntry(date(2014, 12, 31), 2014, 4),
        CalendarEntry(date(2015, 12, 31), 2015, 4),
    ]
    assert [e.fiscal_year for e in _continuous_year_numbers(calendar)] == [
        2012,
        2013,
        2014,
        2015,
    ]


def test_filing_calendar_renumbers_a_changed_numbering_from_the_filings_own_fy():
    def filing(accn, end, fy, fp, start):
        return {
            "accn": accn,
            "end": end,
            "start": start,
            "fy": fy,
            "fp": fp,
            "form": "10-K",
            "filed": f"{int(end[:4])}-03-25",
            "val": 1,
        }

    rows = [
        filing("a1", "2013-01-31", 2012, "FY", "2012-02-01"),
        filing("a2", "2014-01-31", 2013, "FY", "2013-02-01"),
        filing("a3", "2015-01-31", 2015, "FY", "2014-02-01"),
        filing("a4", "2016-01-31", 2016, "FY", "2015-02-01"),
    ]
    facts = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": rows}}}}}
    assert [(e.end.year, e.fiscal_year) for e in build_filing_calendar(facts)] == [
        (2013, 2013),
        (2014, 2014),
        (2015, 2015),
        (2016, 2016),
    ]
    assert [str(r) for r in renumbered_entries(facts)] == [
        "2013-01-31 FY2012 -> FY2013",
        "2014-01-31 FY2013 -> FY2014",
    ]
    assert renumbered_entries(FakeEdgar().facts) == []


# -- a filing's own period is its latest period of the form's length (backlog #310) -----------


def _row(accn, start, end, fy, fp="FY", form="10-K", filed=None):
    return {
        "accn": accn,
        "start": start,
        "end": end,
        "fy": fy,
        "fp": fp,
        "form": form,
        "filed": filed or f"{int(end[:4]) + 1}-01-25",
        "val": 1,
    }


def _facts(rows):
    return {"facts": {"us-gaap": {"Revenues": {"units": {"USD": rows}}}}}


def _apple_like_10k(accn="k09", filed="2009-10-27"):
    """Apple's fiscal 2009 10-K: more facts at the prior year end (balances and the opening of
    the equity statement) than at its own, so the most common end is a year early."""
    prior = [_row(accn, None, "2008-09-27", 2009, filed=filed) for _ in range(5)]
    for row in prior:
        del row["start"]
    years = [
        _row(accn, "2006-10-01", "2007-09-29", 2009, filed=filed),
        _row(accn, "2007-09-30", "2008-09-27", 2009, filed=filed),
        _row(accn, "2008-09-28", "2009-09-26", 2009, filed=filed),
    ]
    return prior + years


def test_a_10k_whose_comparatives_outnumber_its_own_year_is_placed_at_its_own_year():
    periods = _primary_periods(_facts(_apple_like_10k()))
    assert periods["k09"] == (date(2009, 9, 26), 2009, "FY")


def test_a_10q_is_placed_at_its_latest_quarter_or_year_to_date():
    rows = [_row("q", None, "2024-12-31", 2025, "Q2", "10-Q", "2025-08-01") for _ in range(4)]
    for row in rows:
        del row["start"]
    rows += [
        _row("q", "2024-04-01", "2024-06-30", 2025, "Q2", "10-Q", "2025-08-01"),
        _row("q", "2025-01-01", "2025-06-30", 2025, "Q2", "10-Q/A", "2025-08-01"),  # 6 months
    ]
    assert _primary_periods(_facts(rows))["q"] == (date(2025, 6, 30), 2025, "Q2")


def test_a_fact_dated_after_its_filing_is_not_the_filings_own_period():
    rows = [
        _row("k", "2010-02-01", "2011-01-31", 2010, filed="2011-03-30"),
        _row("k", "2011-02-01", "2012-01-31", 2010, filed="2011-03-30"),  # mis-dated
    ]
    assert _primary_periods(_facts(rows))["k"][0] == date(2011, 1, 31)


def test_a_filing_with_only_instants_keeps_the_most_common_end():
    rows = [_row("k", None, "2024-12-31", 2024), _row("k", None, "2024-12-31", 2024)]
    rows += [_row("k", None, "2023-12-31", 2024)]
    for row in rows:
        del row["start"]
    assert _primary_periods(_facts(rows))["k"][0] == date(2024, 12, 31)


def test_an_apple_like_history_gets_one_label_per_year():
    rows = _apple_like_10k() + _apple_like_10k("k09a", "2010-01-25")  # and its amendment
    rows += [_row("k10", "2009-09-27", "2010-09-25", 2010, filed="2010-10-27")]
    rows += [_row("k10", "2008-09-28", "2009-09-26", 2010, filed="2010-10-27")]
    calendar = build_filing_calendar(_facts(rows))
    assert [(e.end.isoformat(), e.fiscal_year) for e in calendar] == [
        ("2009-09-26", 2009),
        ("2010-09-25", 2010),
    ]
    assert label_fact(calendar, "2007-09-30", "2008-09-27") == (2008, "FY", None)
    assert label_fact(calendar, "2008-09-28", "2009-09-26") == (2009, "FY", None)


# -- a fiscal label names one period (backlog #310) --------------------------------------------


def _fact_row(concept, start, end, fy, fp):
    return ("C", concept, start, end, fy, fp, 1.0, "USD", "10-K", "a", "2010-01-01")


def test_two_year_ends_under_one_label_are_a_collision():
    rows = [
        _fact_row("us-gaap:Revenues", "2007-09-30", "2008-09-27", 2009, "FY"),
        _fact_row("us-gaap:Revenues", "2008-09-28", "2009-09-26", 2009, "FY"),
        _fact_row("us-gaap:Assets", None, "2009-09-26", 2009, "FY"),
    ]
    found = label_collisions(rows)
    assert [str(c) for c in found] == ["FY2009 duration: 2008-09-27, 2009-09-26"]
    assert found[0].kind == "duration"


def test_ends_within_the_tolerance_cover_facts_and_unlabelled_rows_are_not_collisions():
    rows = [
        _fact_row("us-gaap:Revenues", "2008-09-28", "2009-09-26", 2009, "FY"),
        _fact_row("us-gaap:Revenues", "2008-09-28", "2009-09-30", 2009, "FY"),  # 4 days
        _fact_row("us-gaap:Assets", None, "2009-09-26", 2009, "FY"),  # an instant, same label
        _fact_row("dei:EntityCommonStockSharesOutstanding", None, "2009-10-16", 2009, "FY"),
        _fact_row("dei:EntityCommonStockSharesOutstanding", None, "2009-10-16", 2009, "FY"),
        _fact_row("us-gaap:Assets", None, "2009-10-16", None, None),
    ]
    assert label_collisions(rows) == []


def test_a_cover_fact_far_from_the_period_end_is_not_a_collision():
    rows = [
        _fact_row("us-gaap:Assets", None, "2025-12-31", 2025, "FY"),
        _fact_row("dei:EntityCommonStockSharesOutstanding", None, "2026-01-31", 2025, "FY"),
    ]
    assert label_collisions(rows) == []


def test_the_fixture_company_has_no_label_problem(ingested):
    _conn, result = ingested
    assert result.label_collisions == []
    assert result.year_breaks == []


def test_year_ends_one_year_apart_must_be_numbered_one_apart():
    calendar = [
        CalendarEntry(date(2007, 9, 29), 2007, 4),
        CalendarEntry(date(2008, 6, 28), 2008, 3),
        CalendarEntry(date(2008, 9, 27), 2009, 4),  # FY2008 skipped
        CalendarEntry(date(2010, 9, 25), 2010, 4),  # two years later: not compared
    ]
    assert [str(b) for b in year_breaks(calendar)] == [
        "FY2007 (2007-09-29) then FY2009 (2008-09-27)"
    ]
    assert year_breaks(build_filing_calendar(FakeEdgar().facts)) == []


def test_ingest_command_names_each_label_problem_and_fails(monkeypatch, db_path, capsys):
    import domains.fundamentals.__main__ as cli
    from domains.fundamentals.universe import get_universe_company
    from shared_kernel.database import get_db_connection

    fake = FakeEdgar()
    rows = fake.facts["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
    clash = next(r for r in rows if r.get("start") == "2024-01-01" and r["end"] == "2024-12-31")
    # an old 10-K (two years before the next) tagged fy 2024: its year end takes FY2024 too
    rows.append(
        {**clash, "start": "2021-01-01", "end": "2021-12-31", "accn": "x-clash", "fy": 2024,
         "fp": "FY", "form": "10-K", "filed": "2022-02-01"}
    )  # fmt: skip
    monkeypatch.setattr(cli, "EdgarClient", lambda: fake)
    monkeypatch.setattr(cli, "get_db_connection", lambda: get_db_connection(db_path))
    company = get_universe_company("AAPL")
    monkeypatch.setattr(cli, "_companies", lambda args: [company])
    monkeypatch.setattr(
        cli, "ingest_company", lambda conn, ticker, **kw: ingest_company(conn, "TST", **kw)
    )
    assert cli.main(["ingest", "--ticker", "AAPL"]) == 1
    out = capsys.readouterr().out
    assert "label names two periods: FY2024 duration: 2021-12-31, 2024-12-31" in out

    monkeypatch.setattr(cli, "EdgarClient", lambda: FakeEdgar())
    assert cli.main(["ingest", "--ticker", "AAPL"]) == 0


# -- each filing's own label kept beside Warren's (backlog #310) -------------------------------


def _stored_labels(conn):
    return [
        tuple(r)
        for r in conn.execute(
            "SELECT accession_no, form, period_end, filed_fiscal_year, filed_fiscal_period, "
            "fiscal_year, fiscal_period FROM filing_labels ORDER BY filed_at, accession_no"
        )
    ]


def test_ingest_stores_one_label_row_per_filing_and_replaces_them_on_reingest(ingested):
    conn, result = ingested
    stored = _stored_labels(conn)
    assert len(stored) == len(result.filing_labels) == len({r[0] for r in stored})
    assert all(r[1] in ("10-K", "10-Q", "10-K/A", "10-Q/A") for r in stored)
    # the fixture numbers its years consecutively: the SEC's fy is Warren's year everywhere
    assert all(r[3] == r[5] and r[4] == r[6] for r in stored if r[2] is not None)
    ingest_company(conn, "TST", client=FakeEdgar())
    assert _stored_labels(conn) == stored


def test_a_renumbered_filing_keeps_the_secs_fy_beside_warrens_label(conn):
    fake = FakeEdgar()

    def year(accn, end, fy):
        start = f"{int(end[:4]) - 1}-02-01"
        return {"accn": accn, "start": start, "end": end, "fy": fy, "fp": "FY", "form": "10-K",
                "filed": f"{end[:4]}-03-25", "val": 1.0}  # fmt: skip

    fake.facts = _facts(
        [
            year("w13", "2013-01-31", 2012),
            year("w14", "2014-01-31", 2013),
            year("w15", "2015-01-31", 2015),
            year("w16", "2016-01-31", 2016),
        ]
    )
    cover = {"accn": "cover", "end": "2015-05-30", "fy": 2016, "fp": "Q1", "form": "10-Q/A",
             "filed": "2015-06-01", "val": 5.0}  # fmt: skip
    fake.facts["facts"]["dei"] = {
        "EntityCommonStockSharesOutstanding": {"units": {"shares": [cover]}}
    }
    result = ingest_company(conn, "TST", client=fake)
    assert [str(r) for r in result.renumbered] == [
        "2013-01-31 FY2012 -> FY2013",
        "2014-01-31 FY2013 -> FY2014",
    ]
    assert _stored_labels(conn) == [
        ("w13", "10-K", "2013-01-31", 2012, "FY", 2013, "FY"),
        ("w14", "10-K", "2014-01-31", 2013, "FY", 2014, "FY"),
        ("w15", "10-K", "2015-01-31", 2015, "FY", 2015, "FY"),
        ("cover", "10-Q/A", None, 2016, "Q1", None, None),  # cover-only: no own period
        ("w16", "10-K", "2016-01-31", 2016, "FY", 2016, "FY"),
    ]


def _revenue_row(companies=frozenset()):
    from domains.fundamentals.concepts import ConceptRow

    return ConceptRow(
        "revenue", "us-gaap:Revenues", 1, "USD", "duration", "Revenue.", companies=companies
    )


def test_a_tag_scoped_to_other_companies_is_skipped_and_counted():
    """Backlog #341: a map row limited to some tickers never stores another company's facts."""
    from domains.fundamentals.ingest import IngestResult, extract_facts

    facts = FakeEdgar().facts
    everyone = IngestResult(ticker="AAPL", cik=TEST_CIK)
    all_rows = extract_facts(TEST_CIK, facts, [_revenue_row()], everyone)
    assert all_rows and everyone.skipped["company_scope"] == 0

    listed = IngestResult(ticker="CAT", cik=TEST_CIK)
    assert extract_facts(TEST_CIK, facts, [_revenue_row(frozenset({"CAT"}))], listed) == all_rows

    other = IngestResult(ticker="AAPL", cik=TEST_CIK)
    assert extract_facts(TEST_CIK, facts, [_revenue_row(frozenset({"CAT"}))], other) == []
    assert other.skipped["company_scope"] == other.facts_seen == everyone.facts_seen


@pytest.mark.parametrize("ticker", ["KO", "AAPL", "XOM"])
def test_other_short_term_borrowings_are_stored_for_pg_only(ticker):
    """Backlog #426: the shipped row reads P&G's 'Other' short-term borrowings; Coca-Cola's sit
    inside its ShortTermBorrowings or beside commercial paper with no total to check, Apple's
    are its commercial paper, so theirs are never stored."""
    from domains.fundamentals.concepts import load_concept_map
    from domains.fundamentals.ingest import IngestResult, extract_facts

    [row] = [r for r in load_concept_map() if r.xbrl_concept == "us-gaap:OtherShortTermBorrowings"]
    assert (row.canonical_name, row.priority, row.companies) == ("short_term_borrowings", 3, {"PG"})
    facts = FakeEdgar().facts
    cash = facts["facts"]["us-gaap"]["CashAndCashEquivalentsAtCarryingValue"]["units"]["USD"][0]
    facts["facts"]["us-gaap"]["OtherShortTermBorrowings"] = {"units": {"USD": [dict(cash, val=98)]}}

    pg = IngestResult(ticker="PG", cik=TEST_CIK)
    [kept] = extract_facts(TEST_CIK, facts, [row], pg)
    assert "us-gaap:OtherShortTermBorrowings" in kept and 98 in kept
    other = IngestResult(ticker=ticker, cik=TEST_CIK)
    assert extract_facts(TEST_CIK, facts, [row], other) == []
    assert other.skipped["company_scope"] == 1


@pytest.mark.parametrize("tag", ["NotesAndLoansPayableCurrent", "NotesAndLoansPayable"])
@pytest.mark.parametrize("ticker", ["XOM", "JNJ", "PG"])
def test_loans_and_notes_payable_are_stored_for_ko_only(tag, ticker):
    """Backlog #432: the shipped rows read Coca-Cola's "Loans and notes payable" line (commercial
    paper and other short-term borrowings); the tags are unchecked for other companies (Exxon's
    line of that name is tagged DebtCurrent and holds its current portion), so theirs are never
    stored."""
    from domains.fundamentals.concepts import load_concept_map
    from domains.fundamentals.ingest import IngestResult, extract_facts

    [row] = [r for r in load_concept_map() if r.xbrl_concept == f"us-gaap:{tag}"]
    assert (row.canonical_name, row.companies) == ("short_term_borrowings", {"KO"})
    facts = FakeEdgar().facts
    cash = facts["facts"]["us-gaap"]["CashAndCashEquivalentsAtCarryingValue"]["units"]["USD"][0]
    facts["facts"]["us-gaap"][tag] = {"units": {"USD": [dict(cash, val=4557)]}}

    ko = IngestResult(ticker="KO", cik=TEST_CIK)
    [kept] = extract_facts(TEST_CIK, facts, [row], ko)
    assert f"us-gaap:{tag}" in kept and 4557 in kept
    other = IngestResult(ticker=ticker, cik=TEST_CIK)
    assert extract_facts(TEST_CIK, facts, [row], other) == []
    assert other.skipped["company_scope"] == 1


def _scoped_tag_kept(tag, item, scope, ticker, priority=1):
    """Whether ingest keeps the shipped row of `tag` for `ticker`, after checking the row."""
    from domains.fundamentals.concepts import load_concept_map
    from domains.fundamentals.ingest import IngestResult, extract_facts

    [row] = [r for r in load_concept_map() if r.xbrl_concept == f"us-gaap:{tag}"]
    assert (row.canonical_name, row.priority, row.companies) == (item, priority, scope)
    assert (row.period_type, row.gate) == ("duration", "optional")
    facts = FakeEdgar().facts
    revenue = facts["facts"]["us-gaap"]["Revenues"]["units"]["USD"][0]
    facts["facts"]["us-gaap"][tag] = {"units": {"USD": [dict(revenue, val=383)]}}
    result = IngestResult(ticker=ticker, cik=TEST_CIK)
    kept = extract_facts(TEST_CIK, facts, [row], result)
    if kept:
        [row_kept] = kept
        assert f"us-gaap:{tag}" in row_kept and 383 in row_kept
    else:
        assert result.skipped["company_scope"] == 1
    return bool(kept)


@pytest.mark.parametrize("ticker", ["WMT", "MSFT", "AAPL", "XOM", "CAT"])
def test_finance_lease_interest_is_stored_for_walmart_and_microsoft_only(ticker):
    """Backlog #497: the shipped row reads Walmart's finance-lease interest, which its debt-only
    interest line leaves out. Backlog #527: Microsoft's too, summed with its cash interest paid on
    debt in place of its interest total (which holds the lease interest, so the engine never adds
    it to that total). Anyone else's is never stored."""
    kept = _scoped_tag_kept(
        "FinanceLeaseInterestExpense", "finance_lease_interest", {"MSFT", "WMT"}, ticker
    )
    assert kept == (ticker in {"WMT", "MSFT"})


@pytest.mark.parametrize("ticker", ["MSFT", "WMT", "AAPL", "CAT"])
def test_interest_paid_on_debt_is_stored_for_microsoft_only(ticker):
    """Backlog #527: `InterestPaid` is Microsoft's cash paid for interest on its debt, before
    capitalising; another company's can hold lease interest or be net of capitalised interest."""
    kept = _scoped_tag_kept("InterestPaid", "interest_paid_on_debt", {"MSFT"}, ticker)
    assert kept == (ticker == "MSFT")


@pytest.mark.parametrize("ticker", ["XOM", "JNJ", "MSFT", "WMT", "AAPL", "KO", "PG", "CAT"])
@pytest.mark.parametrize(
    ("tag", "priority"), [("InterestPaidCapitalized", 1), ("InterestCostsCapitalized", 2)]
)
def test_interest_capitalized_is_stored_for_exxon_and_jnj_only(tag, priority, ticker):
    """Backlog #533: ExxonMobil's interest expense is net of the interest it capitalises, which it
    files under these two tags. Backlog #540: J&J's too ("Interest expense, net of portion
    capitalized"). Another company's figure must be checked first (Apple's InterestCostsIncurred
    is its term debt's interest, not a capitalised amount)."""
    kept = _scoped_tag_kept(tag, "interest_capitalized", {"JNJ", "XOM"}, ticker, priority)
    assert kept == (ticker in {"XOM", "JNJ"})


@pytest.mark.parametrize("ticker", ["XOM", "JNJ", "MSFT", "WMT", "AAPL"])
def test_interest_not_on_debt_is_stored_for_exxon_only(ticker):
    """Backlog #533 (analyst): ExxonMobil's interest expense holds non-debt-related interest,
    which it files as `InterestExpenseOther`; another company's "other" interest can mean
    anything."""
    kept = _scoped_tag_kept("InterestExpenseOther", "interest_not_on_debt", {"XOM"}, ticker)
    assert kept == (ticker == "XOM")


@pytest.mark.parametrize("ticker", ["JNJ", "KO", "PG", "XOM", "AAPL"])
def test_the_effective_rate_is_stored_for_jnj_only_as_a_pure_ratio(ticker):
    """Backlog #542: J&J's stated weighted average effective rate on its long-term debt is filed
    as one undimensioned `pure` value per year end; other companies tag the concept per
    instrument, so theirs are never stored."""
    from domains.fundamentals.concepts import load_concept_map
    from domains.fundamentals.ingest import IngestResult, extract_facts

    tag = "DebtInstrumentInterestRateEffectivePercentage"
    [row] = [r for r in load_concept_map() if r.xbrl_concept == f"us-gaap:{tag}"]
    facts = FakeEdgar().facts
    cash = facts["facts"]["us-gaap"]["CashAndCashEquivalentsAtCarryingValue"]["units"]["USD"][0]
    facts["facts"]["us-gaap"][tag] = {
        "units": {"pure": [dict(cash, val=0.0319)], "USD": [dict(cash, val=5)]}
    }
    result = IngestResult(ticker=ticker, cik=TEST_CIK)
    kept = extract_facts(TEST_CIK, facts, [row], result)
    if ticker == "JNJ":
        [stored] = kept
        assert 0.0319 in stored and "pure" in stored
        assert result.skipped["unit"] == 1  # a USD figure under the tag is not the rate
    else:
        assert kept == [] and result.skipped["company_scope"] == 2


# -- backlog #573: a successor CIK's filings read into the predecessor's history -----------------

SUCCESSOR_CIK = "0000000456"
CUT = date(2026, 4, 1)


def _q(val, start, end, accn, filed, fy=2026, fp="Q1"):
    return {"start": start, "end": end, "val": val, "accn": accn, "fy": fy, "fp": fp,
            "form": "10-Q", "filed": filed}  # fmt: skip


class LinkedEdgar(FakeEdgar):
    """The fixture company as the predecessor, plus a successor with one 10-Q after the cut."""

    def __init__(self, predecessor_after_cut=False):
        super().__init__()
        succ_q = "0000000456-26-000001"
        self.successor = {
            "cik": int(SUCCESSOR_CIK),
            "entityName": "Test Holdings",
            "facts": {"us-gaap": {"Revenues": {"units": {"USD": [
                _q(130, "2026-01-01", "2026-03-31", succ_q, "2026-05-01"),
                _q(120, "2025-01-01", "2025-03-31", succ_q, "2026-05-01", fp="Q1"),  # comparative
                # a successor filing before the cut (a registration-era 10-Q): left out
                _q(999, "2025-10-01", "2025-12-31", "0000000456-26-000000", "2026-03-15",
                   fy=2025, fp="Q4"),
            ]}}}},
        }  # fmt: skip
        self.asked = []
        if predecessor_after_cut:
            rows = self.facts["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
            rows.append(_q(777, "2026-01-01", "2026-03-31", "0000000123-26-000009", "2026-05-02"))

    def get_company_facts(self, cik, refresh=False):
        self.asked.append(cik)
        return self.successor if cik == SUCCESSOR_CIK else self.facts

    def company_facts_fetched_at(self, cik):
        return "2026-09-01T00:00:00Z" if cik == SUCCESSOR_CIK else "2026-10-26T12:00:00Z"


def _linked(conn, client):
    return ingest_company(
        conn, "TST", client=client, successor_cik=SUCCESSOR_CIK, successor_since=CUT
    )


def test_a_successor_quarter_lands_in_the_predecessors_history_with_its_own_filing(conn):
    client = LinkedEdgar()
    result = _linked(conn, client)
    assert client.asked == [TEST_CIK, SUCCESSOR_CIK]
    rows = conn.execute(
        "SELECT cik, value, fiscal_year, fiscal_period, accession_no, filed_at "
        "FROM financial_facts WHERE xbrl_concept = 'us-gaap:Revenues' AND period_end = "
        "'2026-03-31' AND period_start = '2026-01-01'"
    ).fetchall()
    assert [tuple(r) for r in rows] == [
        (TEST_CIK, 130.0, 2026, "Q1", "0000000456-26-000001", "2026-05-01")
    ]
    assert result.cik == TEST_CIK
    labels = conn.execute(
        "SELECT cik, fiscal_year, fiscal_period FROM filing_labels WHERE accession_no = ?",
        ("0000000456-26-000001",),
    ).fetchone()
    assert tuple(labels) == (TEST_CIK, 2026, "Q1")


def test_a_successor_filing_before_the_cut_is_left_out(conn):
    _linked(conn, LinkedEdgar())
    n = conn.execute(
        "SELECT COUNT(*) FROM financial_facts WHERE accession_no = '0000000456-26-000000'"
    ).fetchone()[0]
    assert n == 0


def test_the_predecessors_own_filing_after_the_cut_is_left_out_and_counted(conn):
    """Rule 12g-3: the predecessor may keep filing; from the cut on only the successor counts."""
    result = _linked(conn, LinkedEdgar(predecessor_after_cut=True))
    assert result.skipped["predecessor_after_cut"] == 1
    assert conn.execute(
        "SELECT COUNT(*) FROM financial_facts WHERE accession_no = '0000000123-26-000009'"
    ).fetchone()[0] == 0  # fmt: skip


def test_the_successors_comparative_is_a_later_version_of_the_predecessors_period(conn):
    _linked(conn, LinkedEdgar())
    versions = conn.execute(
        "SELECT accession_no FROM financial_facts WHERE xbrl_concept = 'us-gaap:Revenues' "
        "AND period_start = '2025-01-01' AND period_end = '2025-03-31' ORDER BY filed_at"
    ).fetchall()
    assert versions[-1][0] == "0000000456-26-000001"


def test_a_linked_ingest_records_the_older_download(conn):
    _linked(conn, LinkedEdgar())
    fetched = conn.execute(
        "SELECT companyfacts_fetched_at FROM ingest_runs ORDER BY run_id DESC LIMIT 1"
    ).fetchone()[0]
    assert fetched == "2026-09-01T00:00:00Z"


def test_an_unlinked_ingest_asks_for_one_document(conn):
    client = LinkedEdgar()
    ingest_company(conn, "TST", client=client)
    assert client.asked == [TEST_CIK]


def test_a_successor_without_its_cut_is_refused(conn):
    with pytest.raises(ValueError, match="go together"):
        ingest_company(conn, "TST", client=LinkedEdgar(), successor_cik=SUCCESSOR_CIK)


def test_a_successor_quarter_is_invisible_before_its_filing_date(conn):
    from domains.fundamentals.facts import get_facts

    _linked(conn, LinkedEdgar())
    before = get_facts(conn, TEST_CIK, ["revenue"], "2026-04-30", frequency="quarterly")
    after = get_facts(conn, TEST_CIK, ["revenue"], "2026-05-01", frequency="quarterly")
    assert date(2026, 3, 31) not in {f.period_end for f in before}
    assert any(f.period_end == date(2026, 3, 31) and f.value == 130.0 for f in after)


# -- many opening balances on one date (backlog #671) -----------------------------------------


def _with_openings(day_before=0, **counts):
    """An ingest result whose opening dates hold `counts` tags and whose days before hold
    `day_before` tags each."""
    from domains.fundamentals.ingest import IngestResult

    result = IngestResult(ticker="TST", cik=TEST_CIK)
    for end, n in counts.items():
        day = end.removeprefix("d").replace("_", "-")
        result.opening_concepts[day] = {f"us-gaap:Tag{i}" for i in range(n)}
        before = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
        result.instant_concepts[before] = {f"us-gaap:Year{i}" for i in range(day_before)}
    return result


def test_a_date_with_more_opening_balances_than_the_limit_is_named_oldest_first():
    limit = CROWDED_OPENING_CONCEPTS
    result = _with_openings(d2020_04_01=limit + 3, d2019_01_01=limit + 1, d2018_01_01=limit)
    crowded = crowded_openings(result)
    # at the limit is not crowded; above it is, oldest first, when the day before is empty
    assert crowded == [
        CrowdedOpening(date(2019, 1, 1), limit + 1, 0),
        CrowdedOpening(date(2020, 4, 1), limit + 3, 0),
    ]
    assert str(crowded[0]).startswith(f"2019-01-01 holds {limit + 1} mapped balances")
    assert "the day before, a period end in the filing calendar, holds only 0" in str(crowded[0])
    assert "a period end recorded a day early" in str(crowded[0])
    assert crowded_openings(_with_openings()) == []


def test_a_transition_table_whose_day_before_holds_the_balance_sheet_is_quiet():
    # CAT's ASC 606 day (2018-01-01): 13 us-gaap tags, 160 on 2017-12-31 (analyst, #675)
    assert crowded_openings(_with_openings(day_before=160, d2018_01_01=13)) == []
    # XOM's ASC 842 day if more lines were mapped: still quiet with its 11-tag year end
    assert crowded_openings(_with_openings(day_before=11, d2019_01_01=9)) == []


def test_the_day_before_must_hold_fewer_than_half_as_many_tags():
    assert CROWDED_OPENING_SHARE == 0.5
    # 10 opening tags: a day before with 5 (exactly half) is quiet, with 4 it warns
    assert crowded_openings(_with_openings(day_before=5, d2019_01_01=10)) == []
    assert crowded_openings(_with_openings(day_before=4, d2019_01_01=10)) == [
        CrowdedOpening(date(2019, 1, 1), 10, 4)
    ]
    # an odd count: 7 opening tags, 3 the day before (below 3.5) warns, 4 does not
    assert crowded_openings(_with_openings(day_before=3, d2019_01_01=7)) != []
    assert crowded_openings(_with_openings(day_before=4, d2019_01_01=7)) == []


def test_the_day_before_counts_only_its_own_date():
    result = _with_openings(d2019_01_01=6)
    # tags two days before, or on the opening date itself, are not the day before
    result.instant_concepts["2018-12-30"] = {f"us-gaap:Old{i}" for i in range(20)}
    result.instant_concepts["2019-01-01"] = {f"us-gaap:Tag{i}" for i in range(6)}
    assert crowded_openings(result) == [CrowdedOpening(date(2019, 1, 1), 6, 0)]


def test_ingest_counts_each_tag_once_per_opening_date(conn):
    edgar = FakeEdgar()
    cash = edgar.facts["facts"]["us-gaap"]["CashAndCashEquivalentsAtCarryingValue"]["units"]["USD"]
    # the same opening balance in two filings is one tag on that date
    cash.append(dict(cash[-1], end="2025-01-01", val=7))
    fy2024 = next(r for r in cash if r["accn"] == "0000000123-25-000001")  # the FY2024 10-K
    cash.append(dict(fy2024, end="2025-01-01", val=7))
    result = ingest_company(conn, "TST", client=edgar)
    assert result.opening_balances == 2
    assert result.opening_concepts == {
        "2025-01-01": {"us-gaap:CashAndCashEquivalentsAtCarryingValue"}
    }
    # the day before, the FY2024 year end, holds the mapped instant tags of the test filings
    year_end = result.instant_concepts["2024-12-31"]
    assert "us-gaap:CashAndCashEquivalentsAtCarryingValue" in year_end
    assert result.instant_concepts["2025-01-01"] == result.opening_concepts["2025-01-01"]
    assert crowded_openings(result) == []
    assert crowded_openings(result, limit=0) == []  # one tag against the year end's
    forced = crowded_openings(result, limit=0, share=len(year_end) + 1)  # a share that warns
    assert forced == [CrowdedOpening(date(2025, 1, 1), 1, len(year_end))]


def test_the_ingest_command_warns_on_a_crowded_date_and_still_succeeds(monkeypatch, capsys):
    import argparse
    from contextlib import nullcontext

    import domains.fundamentals.__main__ as cli

    result = _with_openings(d2019_01_01=CROWDED_OPENING_CONCEPTS + 1)
    monkeypatch.setattr(cli, "EdgarClient", lambda: None)
    monkeypatch.setattr(cli, "get_db_connection", lambda: nullcontext(None))
    monkeypatch.setattr(cli, "apply_migrations", lambda conn: None)
    monkeypatch.setattr(cli, "ingest_company", lambda *a, **k: result)
    args = argparse.Namespace(all=False, ticker="AAPL", refresh=False)
    assert cli.cmd_ingest(args) == 0
    out = capsys.readouterr().out
    assert "warning, many opening balances on one date: 2019-01-01 holds" in out


def test_a_first_of_month_end_recorded_a_day_early_makes_its_balances_opening_balances():
    # the failure the warning is for (analyst, #671): Apple's Q2 FY2017 ended 2017-04-01; with
    # the calendar holding 2017-03-31 instead, its balances read as opening balances
    right = [CalendarEntry(end=date(2017, 4, 1), fiscal_year=2017, quarter=2)]
    early = [CalendarEntry(end=date(2017, 3, 31), fiscal_year=2017, quarter=2)]
    assert label_fact(right, None, "2017-04-01") == (2017, "Q2", None)
    assert is_opening_balance(early, date(2017, 4, 1))
    assert label_fact(early, None, "2017-04-01") == (None, None, None)
    # every first-of-month end stored today holds 6 or more mapped tags: such a date warns
    # every first-of-month end stored today holds 6 or more mapped tags, and the day before such
    # an end holds none: such a date warns
    assert crowded_openings(_with_openings(d2017_04_01=6)) == [
        CrowdedOpening(date(2017, 4, 1), 6, 0)
    ]
