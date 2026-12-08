"""The same-day order past the facts selection (backlog #765 item 1): a same-day amendment comes
after its original in the notes (`side_of_recast`, `meaning_state`, the change and recast
sorts), in a derived quarter on one basis (`_Basis`), in the first-reported quarter rule, and in
the filing a refusal names (`period_accessions`). None of the eight companies has such a day."""

from datetime import date
from types import SimpleNamespace

import pytest

from domains.analysis.math_engine import period_accessions
from domains.fundamentals import facts
from domains.fundamentals.facts import (
    FilingDates,
    MeaningChange,
    Recast,
    dating_changes,
    fact_moment,
    filing_dates,
    get_facts,
    item_recasts,
    meaning_state,
    side_of_recast,
    tag_meaning_changes,
    version_dates,
)
from domains.fundamentals.schemas import Fact
from tests.fundamentals.conftest import TEST_CIK

D = date(2031, 3, 3)
EARLY = date(2030, 3, 2)
# accession numbers on both sides of each other, so no test passes by accession order alone
LOW, HIGH = "0000000123-31-000001", "0000000123-31-000009"
OLD = "0000000123-30-000005"
FY2030 = (date(2030, 1, 1), date(2030, 12, 31))
FY2029 = (date(2029, 1, 1), date(2029, 12, 31))
TAG, OTHER = "us-gaap:Revenues", "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"


def row(conn, accession, form, period, value, fp, filed_at=D, tag=TAG):
    conn.execute(
        "INSERT INTO financial_facts (cik, xbrl_concept, period_start, period_end, fiscal_year, "
        "fiscal_period, value, unit, form, accession_no, filed_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 'USD', ?, ?, ?)",
        (
            TEST_CIK,
            tag,
            *(d.isoformat() for d in period),
            period[1].year,
            fp,
            value,
            form,
            accession,
            filed_at.isoformat(),
        ),
    )


def label(conn, accession, form, fy, fp, filed_at=D):
    conn.execute(
        "INSERT INTO filing_labels (cik, accession_no, form, filed_at, period_end, "
        "filed_fiscal_year, filed_fiscal_period, fiscal_year, fiscal_period) "
        "VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?)",
        (TEST_CIK, accession, form, filed_at.isoformat(), fy, fp, fy, fp),
    )


def annual(conn, accession, form, values, fy=2030, filed_at=D, tag=TAG):
    """A 10-K or 10-K/A: `values` maps a year to its revenue."""
    for period, value in values.items():
        row(conn, accession, form, period, value, "FY", filed_at, tag)
    label(conn, accession, form, fy, "FY", filed_at)


def fact(accession=None, filed_at=D, derived=False, inputs=(), tag=TAG, period=FY2029):
    return Fact(
        canonical_name="revenue",
        xbrl_concept=tag,
        period_start=period[0],
        period_end=period[1],
        value=1.0,
        unit="USD",
        accession_no=accession,
        filed_at=filed_at,
        derived=derived,
        inputs=list(inputs),
    )


DATES = FilingDates({OLD: EARLY, LOW: D, HIGH: D}, {LOW})  # LOW amends HIGH, filed the same day


# -- Step 1: filing dates that know a day's order, one moment per figure ---------------------


def test_filing_dates_carry_the_same_day_order(ingested):
    conn, _ = ingested
    annual(conn, HIGH, "10-K", {FY2030: 500})
    annual(conn, LOW, "10-K/A", {FY2030: 510})
    every = filing_dates(conn, TEST_CIK)
    assert isinstance(every, FilingDates) and every[LOW] == every[HIGH] == D
    assert every.later == {LOW}
    on_the_day = filing_dates(conn, TEST_CIK, D)
    assert isinstance(on_the_day, FilingDates) and on_the_day.later == {LOW}
    before = filing_dates(conn, TEST_CIK, date(2031, 3, 2))  # point-in-time: neither is public
    assert LOW not in before and HIGH not in before and before.later == frozenset()
    # the dict is the same as before #765: every accession's first filing date, read straight
    # from the stored figures (backlog #776 item 1; the old check compared the dict to itself)
    stored = {
        r["accession_no"]: date.fromisoformat(r["filed_at"])
        for r in conn.execute(
            "SELECT accession_no, MIN(filed_at) AS filed_at FROM financial_facts "
            "WHERE cik = ? GROUP BY accession_no",
            (TEST_CIK,),
        )
        if r["filed_at"]
    }
    assert dict(every) == stored and {LOW, HIGH} <= set(stored)
    assert dict(on_the_day) == {a: d for a, d in stored.items() if d <= D}


def test_a_figures_moment():
    assert fact_moment(fact(LOW), DATES) == (D, 1)
    assert fact_moment(fact(HIGH), DATES) == (D, 0)
    assert fact_moment(fact(LOW), {LOW: D}) == (D, 0)  # a plain dict: no order, as before
    assert fact_moment(fact(LOW), None) == (D, 0)
    # a derived figure: its newest input's, tier 1 when an input of that date comes later
    assert fact_moment(fact(None, D, True, [OLD, LOW]), DATES) == (D, 1)
    assert fact_moment(fact(None, D, True, [OLD, HIGH]), DATES) == (D, 0)
    later_old = FilingDates({OLD: EARLY, HIGH: D}, {OLD})  # the later input is on an older day
    assert fact_moment(fact(None, D, True, [OLD, HIGH]), later_old) == (D, 0)
    assert fact_moment(fact(None, D, True, ["unknown"]), DATES) == (D, 0)


def test_a_recast_found_in_the_amendment_carries_its_tier(ingested):
    conn, _ = ingested
    annual(conn, OLD, "10-K", {FY2029: 400}, fy=2029, filed_at=EARLY)
    annual(conn, HIGH, "10-K", {FY2030: 500, FY2029: 400})
    annual(conn, LOW, "10-K/A", {FY2030: 500, FY2029: 300})
    (recast,) = [r for r in item_recasts(conn, TEST_CIK, "revenue", D) if r.filed_at == D]
    assert (recast.accession_no, recast.tier, recast.moment) == (LOW, 1, (D, 1))


def test_a_meaning_change_found_in_the_amendment_carries_its_tier(ingested):
    conn, _ = ingested
    FY2028 = (date(2028, 1, 1), date(2028, 12, 31))
    annual(conn, OLD, "10-K", {FY2028: 400, FY2029: 450}, fy=2029, filed_at=EARLY)
    annual(conn, HIGH, "10-K", {FY2028: 400, FY2029: 450})
    # the amendment gives the tag a new meaning and keeps the old figures under another tag
    annual(conn, LOW, "10-K/A", {FY2028: 420, FY2029: 470})
    for period, value in {FY2028: 400, FY2029: 450}.items():
        row(conn, LOW, "10-K/A", period, value, "FY", tag=OTHER)
    (change,) = [c for c in tag_meaning_changes(conn, TEST_CIK, ["revenue"], D) if c.filed_at == D]
    assert (change.accession_no, change.tier) == (LOW, 1)


def test_changes_and_recasts_of_one_day_sort_the_original_first():
    change = dict(canonical_name="revenue", form="10-K", filed_at=D, periods=[])
    original = MeaningChange(xbrl_concept=TAG, other_concept=OTHER, accession_no=HIGH, **change)
    sales = "us-gaap:SalesRevenueNet"
    amended = MeaningChange(
        xbrl_concept=sales, other_concept=OTHER, accession_no=LOW, tier=1, **change
    )
    # each change dates a figure of its own tag; by (date, accession) the amendment came first
    figures = [fact(HIGH), fact(LOW, tag=sales)]
    assert dating_changes(figures, [amended, original], DATES) == [original, amended]
    # two changes of one tag on one day: the original's dates the figure
    again = MeaningChange(xbrl_concept=TAG, other_concept=sales, accession_no=LOW, tier=1, **change)
    assert meaning_state(fact(LOW), [again, original], DATES)[1] is original


# -- Step 2: the notes read the order --------------------------------------------------------


def test_versions_are_moments(ingested):
    conn, _ = ingested
    annual(conn, OLD, "10-K", {FY2029: 400}, fy=2029, filed_at=EARLY)
    annual(conn, HIGH, "10-K", {FY2030: 500, FY2029: 400})
    annual(conn, LOW, "10-K/A", {FY2030: 480})
    versions = version_dates(conn, TEST_CIK, "revenue", D)
    assert versions[(*FY2029, TAG)] == [(EARLY, 0), (D, 0)]
    assert versions[(*FY2030, TAG)] == [(D, 0), (D, 1)]


def test_a_period_only_the_original_reported_sits_before_a_recast_in_its_amendment(ingested):
    # FY2029 is reported by an earlier 10-K and by the original; the amendment, filed the same
    # day, recasts FY2030 and does not report FY2029. By date FY2029 read "after".
    conn, _ = ingested
    annual(conn, OLD, "10-K", {FY2029: 400}, fy=2029, filed_at=EARLY)
    annual(conn, HIGH, "10-K", {FY2030: 500, FY2029: 400})
    annual(conn, LOW, "10-K/A", {FY2030: 480})
    (recast,) = [r for r in item_recasts(conn, TEST_CIK, "revenue", D) if r.filed_at == D]
    assert (recast.accession_no, recast.tier) == (LOW, 1)
    versions = version_dates(conn, TEST_CIK, "revenue", D)
    dates = filing_dates(conn, TEST_CIK, D)
    latest = {
        (f.period_start, f.period_end): f
        for f in get_facts(conn, TEST_CIK, ["revenue"], D)
        if f.fiscal_year in (2029, 2030)
    }
    assert side_of_recast(latest[FY2029], recast, versions, dates) == "before"
    assert side_of_recast(latest[FY2030], recast, versions, dates) == "after"


def test_a_figure_from_the_original_keeps_the_old_meaning_of_a_change_in_its_amendment():
    change = MeaningChange("revenue", TAG, OTHER, LOW, "10-K/A", D, [], tier=1)
    assert meaning_state(fact(HIGH), [change], DATES) == ("old", change)
    assert meaning_state(fact(LOW), [change], DATES) == ("new", change)
    # by date alone (a plain dict and a change with no tier, as before #765) it read "new"
    untiered = MeaningChange("revenue", TAG, OTHER, LOW, "10-K/A", D, [])
    assert meaning_state(fact(HIGH), [untiered], dict(DATES)) == ("new", untiered)
    # a derived figure from both filings of the day is a mix
    derived = fact(None, D, True, [HIGH, LOW], tag=f"{TAG} − {TAG}")
    assert meaning_state(derived, [change], DATES) == ("mixed", change)


@pytest.mark.parametrize(
    ("inputs", "side"), [([HIGH, LOW], "mixed"), ([OLD, HIGH], "before"), ([LOW], "after")]
)
def test_a_derived_quarter_sits_by_its_inputs_moments(inputs, side):
    recast = Recast("revenue", LOW, "10-K/A", D, [], tier=1)
    assert side_of_recast(fact(None, D, True, inputs), recast, {}, DATES) == side


# -- Step 3: derived quarters and the refusal's filing read the order ------------------------

H1 = (date(2031, 1, 1), date(2031, 6, 30))
M9 = (date(2031, 1, 1), date(2031, 9, 30))
FY2031 = (date(2031, 1, 1), date(2031, 12, 31))
Q1 = (date(2031, 1, 1), date(2031, 3, 31))
Q2 = (date(2031, 4, 1), date(2031, 6, 30))
Q4 = (date(2031, 10, 1), date(2031, 12, 31))
QD = date(2031, 11, 4)  # the Q3 10-Q and its same-day 10-Q/A
YD = date(2032, 2, 20)  # the 10-K and its same-day 10-K/A


def quarter_filing(conn, accession, form, fp, values, filed_at):
    for period, (value, label_fp) in values.items():
        row(conn, accession, form, period, value, label_fp, filed_at)
    label(conn, accession, form, 2031, fp, filed_at)


def quarters(conn, as_of, mode="latest", one_basis=False):
    return {
        f.fiscal_period: f
        for f in get_facts(conn, TEST_CIK, ["revenue"], as_of, mode, "quarterly", one_basis)
        if f.fiscal_year == 2031
    }


def test_a_derived_quarter_takes_the_minuend_from_the_amendment_that_recast_its_half(ingested):
    # Q3 = M9 − H1. The Q3 10-Q repeats H1 (210) and gives M9 (330); its 10-Q/A, filed the same
    # day, recasts H1 (200) and M9 (320). By date the original's M9 (old basis) was kept beside
    # the amendment's H1: 330 − 200 = 130. By moment the amendment's M9: 320 − 200 = 120.
    conn, _ = ingested
    quarter_filing(conn, OLD, "10-Q", "Q1", {Q1: (100, "Q1")}, date(2031, 5, 1))
    quarter_filing(
        conn,
        "0000000123-31-000004",
        "10-Q",
        "Q2",
        {Q2: (110, "Q2"), H1: (210, "H1")},
        date(2031, 8, 1),
    )
    quarter_filing(conn, HIGH, "10-Q", "Q3", {H1: (210, "H1"), M9: (330, "M9")}, QD)
    quarter_filing(conn, LOW, "10-Q/A", "Q3", {H1: (200, "H1"), M9: (320, "M9")}, QD)
    q3 = quarters(conn, QD, one_basis=True)["Q3"]
    assert q3.derived and q3.value == 120
    assert LOW in q3.inputs and HIGH not in q3.inputs


def test_a_q4_only_the_amendment_reports_gives_way_to_the_originals_derivation(ingested):
    # first-reported mode: the 10-K gives the year, its same-day 10-K/A gives the year and the
    # fourth quarter on its own. The derivation from the 10-K was public first (by date, a tie
    # kept the amendment's own figure).
    conn, _ = ingested
    quarter_filing(conn, OLD, "10-Q", "Q3", {M9: (300, "M9")}, QD)
    quarter_filing(conn, HIGH, "10-K", "FY", {FY2031: (420, "FY")}, YD)
    quarter_filing(conn, LOW, "10-K/A", "FY", {FY2031: (420, "FY"), Q4: (120, "Q4")}, YD)
    q4 = quarters(conn, YD, mode="first_reported")["Q4"]
    assert q4.derived and q4.value == 120 and set(q4.inputs) == {HIGH, OLD}
    # latest mode keeps the amendment's own figure, as before
    latest = quarters(conn, YD)["Q4"]
    assert (latest.derived, latest.accession_no) == (False, LOW)


def test_a_refusal_names_the_amendment_as_the_newest_filing_read():
    history = SimpleNamespace(
        annual={
            ("revenue", 2030): fact(HIGH, period=FY2030),  # the higher accession number
            ("ebit", 2030): fact(LOW, period=FY2030),
        }
    )
    params = {"fiscal_year": 2030, "quarter": None}
    assert period_accessions(history, "flow_item_not_reported", params, DATES) == [LOW]
    # without the day's order, the accession number decides, as before #765
    assert period_accessions(history, "flow_item_not_reported", params) == [HIGH]


def test_the_facts_layer_reads_its_own_rows_order(ingested):
    conn, _ = ingested
    annual(conn, HIGH, "10-K", {FY2030: 500})
    annual(conn, LOW, "10-K/A", {FY2030: 510})
    rows = facts._rows_by_period(conn, TEST_CIK, ["revenue"], D)
    dates = facts._dates_of(rows)
    assert dates[LOW] == dates[HIGH] == D and dates.later == {LOW}
