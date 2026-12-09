"""Backlog #785 item 5 part 2a: a streak of one-way quarter-1 misses, and its test."""

import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from domains.analysis.text import Lesson
from domains.evaluation import run_ranges as RN
from domains.evaluation import scaled_ranges as S
from domains.evaluation import streak as ST
from domains.evaluation.harness import parse_label

D = date(2024, 12, 31)


def row(period, error, filed=date(2024, 1, 1), origin=None, item="revenue", ticker="AAA",
        status="ok"):  # fmt: skip
    return ST.H1Row(origin or f"{ticker}_{period}", ticker, item, period, filed,
                    error if status == "ok" else None, status)  # fmt: skip


def quarters(labels_errors, **kw):
    return [row(p, e, **kw) for p, e in labels_errors]


SEQ = ["FY2023Q3", "FY2023Q4", "FY2024Q1", "FY2024Q2", "FY2024Q3"]


def run(rows, flags=None, on=D, ends=None, item="revenue"):
    return ST.streak(rows, "AAA", item, on, flags or {}, ends)


# -- the rule -----------------------------------------------------------------------------------


def test_four_negative_quarters_are_a_streak_with_its_periods():
    s = run(quarters([("FY2023Q3", 0.02)] + [(p, -0.01) for p in SEQ[1:]]))
    assert (s.n, s.direction, s.first_period, s.last_period, s.ended_by) == (
        4, "forecast_above", "FY2023Q4", "FY2024Q3", "sign")  # fmt: skip
    assert s.on


def test_three_do_not_fire():
    s = run(quarters([("FY2023Q4", -0.01), ("FY2024Q1", 0.01), ("FY2024Q2", 0.02),
                      ("FY2024Q3", 0.03)]))  # fmt: skip
    assert (s.n, s.direction, s.on) == (3, "forecast_below", False)


def test_one_quarter_is_one_miss_the_median_of_its_quarter_1_rows():
    rows = quarters([(p, -0.01) for p in SEQ[:4]])
    # the newest quarter: three origins, median positive though one is negative
    rows += [row("FY2024Q3", e, origin=f"o{i}") for i, e in enumerate((-0.05, 0.01, 0.02))]
    s = run(rows)
    assert (s.n, s.direction, s.ended_by) == (1, "forecast_below", "sign")


def test_a_row_filed_after_the_date_is_not_read():
    rows = quarters([(p, -0.01) for p in SEQ[:4]])
    rows.append(row("FY2024Q3", 0.05, filed=D + timedelta(days=1)))
    s = run(rows)
    assert (s.n, s.last_period, s.direction) == (4, "FY2024Q2", "forecast_above")


def test_a_change_of_basis_ends_the_run_and_is_not_skipped():
    # J&J-like: four quarters of one sign, but the third from the end is flagged (Kenvue)
    rows = quarters([(p, -0.01) for p in SEQ])
    flags = {("AAA_FY2024Q1", "FY2024Q1", "revenue"): date(2024, 1, 1)}
    s = run(rows, flags)
    assert (s.n, s.first_period, s.ended_by) == (2, "FY2024Q2", "basis_change")


def test_a_flag_on_the_other_item_does_not_count():
    rows = quarters([(p, -0.01) for p in SEQ])
    flags = {("AAA_FY2024Q1", "FY2024Q1", "ebit"): date(2024, 1, 1)}
    assert run(rows, flags).n == 5


def test_a_flag_dated_after_the_date_is_not_read_and_an_undated_one_is():
    rows = quarters([(p, -0.01) for p in SEQ])
    key = ("AAA_FY2024Q1", "FY2024Q1", "revenue")
    assert run(rows, {key: D + timedelta(days=1)}).n == 5
    assert run(rows, {key: None}).ended_by == "basis_change"


def test_the_newest_quarter_flagged_gives_zero_not_an_older_run():
    rows = quarters([(p, -0.01) for p in SEQ])
    s = run(rows, {("AAA_FY2024Q3", "FY2024Q3", "revenue"): None})
    assert (s.n, s.direction, s.last_period, s.ended_by) == (0, None, "FY2024Q3", "basis_change")


def test_a_reported_quarter_with_no_ok_row_stops_the_walk_even_when_newest():
    rows = quarters([(p, -0.01) for p in SEQ[:4]])
    rows.append(row("FY2024Q3", None, status="excluded"))
    s = run(rows)
    assert (s.n, s.last_period, s.ended_by) == (0, "FY2024Q3", "no_miss")
    rows = quarters([(p, -0.01) for p in SEQ if p != "FY2024Q1"])
    rows.append(row("FY2024Q1", None, status="excluded"))
    assert (run(rows).n, run(rows).ended_by) == (2, "no_miss")


def test_a_gap_a_zero_and_the_start_of_history_end_it():
    rows = quarters([(p, -0.01) for p in SEQ if p != "FY2024Q1"])
    assert (run(rows).n, run(rows).ended_by) == (2, "gap")
    rows = quarters([(p, -0.01) for p in SEQ[2:]] + [("FY2023Q4", 0.0)])
    assert (run(rows).n, run(rows).ended_by) == (3, "zero")
    rows = quarters([(p, -0.01) for p in SEQ])
    assert (run(rows).n, run(rows).ended_by) == (5, "history")


def test_a_quarter_not_yet_reported_between_is_a_gap_not_history():
    rows = quarters([(p, -0.01) for p in SEQ])
    rows.append(row("FY2023Q2", -0.01))
    rows = [r for r in rows if r.period != "FY2023Q3"]
    rows.append(row("FY2023Q3", -0.01, filed=D + timedelta(days=5)))
    assert (run(rows).n, run(rows).ended_by) == (4, "gap")


def test_a_company_whose_filings_stop_gets_history_cut():
    rows = quarters([(p, -0.01) for p in SEQ])
    s = run(rows, ends=date(2024, 8, 3))
    assert (s.n, s.ended_by, s.last_period) == (0, "history_cut", "FY2024Q3")
    assert run(rows, ends=D + timedelta(days=1)).n == 5


def test_no_reported_quarter_is_history_with_nothing():
    s = run(quarters([(p, -0.01) for p in SEQ], filed=D + timedelta(days=1)))
    assert (s.n, s.last_period, s.ended_by) == (0, None, "history")


def test_labels_roll_from_q1_back_to_the_year_before_q4():
    labels = ["FY2009Q3", "FY2009Q4", "FY2010Q1", "FY2010Q2"]  # Walmart- or Apple-like labels
    s = run(quarters([(p, 0.01) for p in labels]))
    assert (s.n, s.first_period) == (4, "FY2009Q3")
    assert ST._previous("FY2010Q1") == "FY2009Q4"
    assert parse_label(ST._previous("FY2024Q4")) == (2024, 3)


def test_other_items_and_companies_are_not_read():
    rows = quarters([(p, -0.01) for p in SEQ])
    rows += quarters([(p, 0.01) for p in SEQ], item="ebit")
    rows += quarters([(p, 0.01) for p in SEQ], ticker="BBB")
    assert run(rows).direction == "forecast_above"
    assert run(rows, item="ebit").direction == "forecast_below"


# -- the note -----------------------------------------------------------------------------------


def test_the_note_carries_the_items_stored_test():
    s = run(quarters([(p, -0.01) for p in SEQ]))
    test = {"items": {"revenue": {"earned": True, "coverage_on": 0.6}}}
    n = ST.note(s, test)
    assert n.code == "forecast_streak"
    assert n.params == {
        "item": "revenue", "direction": "forecast_above", "n_quarters": 5,
        "first_period": "FY2023Q3", "last_period": "FY2024Q3", "last_filed_at": "2024-01-01",
        "min_quarters": 4, "horizon": 1, "ended_by": "history", "basis_checked": True,
        "test": {"earned": True, "coverage_on": 0.6},
    }  # fmt: skip
    assert ST.note(s, None).params["test"] is None
    assert ST.note(s, None, basis_checked=False).params["basis_checked"] is False
    assert "above" in n.text and "5" in n.text


# -- lessons ------------------------------------------------------------------------------------


def test_every_range_code_has_a_lesson_with_a_warren_rule_and_the_codes_constants():
    assert set(RN.RANGE_LESSONS) == {
        "scale_not_yet", "scale_at_floor", "range_very_wide", "forecast_streak"}  # fmt: skip
    for lesson in RN.RANGE_LESSONS.values():
        assert isinstance(lesson, Lesson) and lesson.group in RN.RANGE_GROUPS
        assert lesson.warren_rule
        lesson.text()  # every placeholder is filled
    L = RN.RANGE_LESSONS
    assert L["forecast_streak"].params == {"min_quarters": ST.MIN_QUARTERS}
    assert L["range_very_wide"].params == {"threshold": RN.VERY_WIDE}
    assert L["scale_at_floor"].params == {"revenue_floor": S.FLOOR["revenue"],
                                          "ebit_floor": S.FLOOR["ebit"]}  # fmt: skip
    assert L["scale_not_yet"].params == {"min_own_pairs": S.MIN_OWN_PAIRS,
                                         "min_own_quarters": S.MIN_OWN_QUARTERS}  # fmt: skip


# -- the test -----------------------------------------------------------------------------------


def srow(ticker, inside, q=1, as_of="2022-01-01", actual=None):
    """A scored range row: p10 0, p90 1; inside or below."""
    value = 0.5 if inside else (-1.0 if actual is None else actual)
    return {"ticker": ticker, "as_of": as_of, "period_end": f"2022-{3 * q:02d}-28",
            "p10": 0.0, "p90": 1.0, "actual": value, "status": "ok"}  # fmt: skip


def test_within_difference_weights_by_on_rows_and_skips_one_sided_companies():
    on = [srow("A", False), srow("A", True), srow("B", False), srow("C", False)]
    off = [srow("A", True)] * 4 + [srow("B", True)] * 2
    # A: off 1.0 − on 0.5 = 0.5 (w 2); B: 1.0 − 0 = 1 (w 1); C has no off rows
    assert ST.within_difference(on, off) == pytest.approx((2 * 0.5 + 1) / 3)
    assert ST.within_difference(on, off, leave="A") == pytest.approx(1.0)
    assert ST.within_difference(on[3:], off) is None


def test_one_company_alone_cannot_earn_the_verdict():
    # Apple-like: A's on rows all outside; B's streak rows cover better than its others
    on = [srow("A", False, q) for q in (1, 2, 3, 4)] * 3 + [srow("B", True, q) for q in (1, 2)]
    off = [srow("A", True, q) for q in (1, 2, 3, 4)] * 3 + [srow("B", False, q) for q in (1, 2)]
    off += [srow("B", True, q) for q in (1, 2)] * 3
    x = ST.item_test(on, off, "revenue", {("A", "2022-01-01"): "forecast_above",
                                          ("B", "2022-01-01"): "forecast_above"})  # fmt: skip
    assert x.difference > 0 and x.leave_one_out["A"] < 0
    assert not x.earned


def test_a_consistent_gap_earns_it_and_the_side_share_reads_the_direction():
    on, off = [], []
    for t in ("A", "B", "C"):
        for q in (1, 2, 3, 4):
            on += [srow(t, False, q), srow(t, True, q)]
            off += [srow(t, True, q)] * 3
    dirs = {(t, "2022-01-01"): "forecast_above" for t in "ABC"}
    x = ST.item_test(on, off, "revenue", dirs)
    assert x.earned and x.difference == pytest.approx(0.5)
    assert x.interval[0] > 0
    assert x.outside_on_streak_side == 1.0  # below p10 under a forecast-above streak
    dirs = {(t, "2022-01-01"): "forecast_below" for t in "ABC"}
    assert ST.item_test(on, off, "revenue", dirs).outside_on_streak_side == 0.0


def test_no_gap_does_not_earn_it():
    rows = [srow(t, i % 2 == 0, q) for t in "AB" for q in (1, 2, 3, 4) for i in range(4)]
    x = ST.item_test(rows, rows, "ebit", {(t, "2022-01-01"): "forecast_below" for t in "AB"})
    assert x.difference == 0 and not x.earned


def test_the_interval_resamples_quarters_for_on_and_off_together():
    on = [srow("A", False, 1), srow("A", True, 2)]
    off = [srow("A", True, 1), srow("A", True, 2)]
    a = ST.difference_interval(on, off)
    assert a == ST.difference_interval(on, off)  # seeded
    assert 0 <= a[0] <= a[1] <= 1
    assert ST.difference_interval(on, []) is None


def test_write_and_read_back(tmp_path):
    t = ST.StreakTest(
        date(2026, 11, 30), "abc",
        {item: ST.ItemTest(item, item == "revenue", 0.6, 0.85, 0.2, [0.1, 0.3], 10, 90, {},
                           {}, 0.9, {}) for item in ST.ITEMS},
        {item: {"all": 0.1, "months": 70} for item in ST.ITEMS}, {},
    )  # fmt: skip
    path = tmp_path / "streak_test.json"
    ST.write(t, path)
    back = ST.stored_test(path)
    assert back == json.loads(path.read_text())
    assert back["items"]["revenue"]["earned"] is True
    assert back["items"]["ebit"]["earned"] is False
    assert back["items"]["revenue"]["fire_share"] == 0.1
    assert ST.stored_test(tmp_path / "none.json") is None


def test_the_command_takes_its_flags():
    from domains.evaluation import __main__ as cli

    args = cli.build_parser().parse_args(["ranges", "streak-test", "--out", "x.md", "--write"])
    assert (args.out, args.write, args.func) == (Path("x.md"), True, cli.cmd_ranges_streak_test)
