"""Backlog #799 item 1: would correcting the recent one-way misses have helped (a report only)."""

import math
from datetime import date
from pathlib import Path

import numpy as np
import pytest

from domains.evaluation import bias_check as B
from domains.evaluation import ranges as R
from domains.evaluation import run_ranges as RN
from domains.evaluation import streak as ST
from tests.evaluation.test_run_ranges import add_origin


def h1(period, error, filed, origin=None, ticker="TST", item="revenue"):
    return ST.H1Row(origin or f"{ticker}_{period}", ticker, item, period, filed, error,
                    "ok" if error is not None else "missing")  # fmt: skip


def year(misses, start_fy=2021, filed_from=date(2021, 5, 1)):
    """Consecutive quarters FY<start>Q1…, each filed 90 days after the one before."""
    out = []
    for i, e in enumerate(misses):
        fy, q = start_fy + i // 4, i % 4 + 1
        out.append(h1(f"FY{fy}Q{q}", e, date.fromordinal(filed_from.toordinal() + 90 * i)))
    return out


ON = date(2030, 1, 1)


# -- the history and the correction ---------------------------------------------------------


def test_the_history_takes_each_quarters_median_filed_by_the_date():
    rows = [h1("FY2021Q1", 0.1, date(2021, 5, 1), "a"), h1("FY2021Q1", 0.3, date(2021, 5, 1), "b"),
            h1("FY2021Q1", 0.2, date(2021, 5, 1), "c"),
            h1("FY2021Q2", 0.9, date(2021, 8, 1))]  # fmt: skip
    h = B.history(rows, "TST", "revenue", date(2021, 7, 1), {})
    assert h.misses == [0.2] and h.ended_by == "history"  # Q2 is not filed yet


def test_a_flag_after_the_date_is_not_read_and_one_on_it_ends_the_history():
    rows = year([0.1, 0.2, 0.3, 0.4, 0.5])
    key = (rows[2].origin_id, rows[2].period, "revenue")
    late = B.history(rows, "TST", "revenue", ON, {key: date(2031, 1, 1)})
    assert late.misses == [0.1, 0.2, 0.3, 0.4, 0.5]
    on = B.history(rows, "TST", "revenue", ON, {key: ON})
    assert on.misses == [0.4, 0.5] and on.ended_by == "basis_change"
    undated = B.history(rows, "TST", "revenue", ON, {key: None})
    assert undated.misses == [0.4, 0.5]


def test_a_flagged_quarter_is_not_skipped_so_bases_never_mix():
    # J&J-shaped: four old-basis quarters, a restated one, three new-basis ones
    rows = year([0.5, 0.5, 0.5, 0.5, 0.0, -0.1, -0.1, -0.1])
    key = (rows[4].origin_id, rows[4].period, "revenue")
    h = B.history(rows, "TST", "revenue", ON, {key: None})
    assert h.misses == [-0.1, -0.1, -0.1] and B.correction(h) is None


def test_a_missing_quarter_or_one_with_no_miss_ends_the_history():
    rows = year([0.1, 0.2, 0.3, 0.4, 0.5, 0.6])
    gap = [r for r in rows if r.period != "FY2021Q4"]
    h = B.history(gap, "TST", "revenue", ON, {})
    assert h.misses == [0.5, 0.6] and h.ended_by == "gap"
    none = [r if r.period != "FY2022Q1" else h1(r.period, None, r.filed_at) for r in rows]
    h = B.history(none, "TST", "revenue", ON, {})
    assert h.misses == [0.6] and h.ended_by == "no_miss"


def test_a_cut_company_has_no_history():
    h = B.history(year([0.1] * 6), "TST", "revenue", ON, {}, coverage_ends=date(2029, 1, 1))
    assert h == B.History([], "history_cut")


def test_the_correction_is_the_mean_of_the_newest_four():
    assert B.correction(B.History([9.0, 0.1, 0.2, 0.3, 0.4], "history")) == pytest.approx(0.25)
    assert B.correction(B.History([0.1, 0.2, 0.3], "history")) is None


# -- Trigg's signal ---------------------------------------------------------------------------


def test_trigg_climbs_to_one_on_a_steady_one_way_run_and_stays_near_zero_when_alternating():
    # E starts at 0 and M at the first absolute miss, so a steady run gives 1 − (1 − α)^n
    assert B.trigg([0.2] * 8) == pytest.approx(1 - 0.9**8)
    assert B.trigg([-0.2] * 200) == pytest.approx(-1.0)
    assert abs(B.trigg([0.2, -0.2] * 40)) < 0.1
    assert B.trigg([]) == 0.0 and B.trigg([0.0, 0.0]) == 0.0
    rng = np.random.default_rng(1)
    assert all(-1 <= B.trigg(list(rng.normal(size=12))) <= 1 for _ in range(200))


def test_the_gate_fires_only_at_the_alarm():
    rows = [{"b": 0.3, "signal": 0.51}, {"b": 0.3, "signal": -0.6}, {"b": 0.3, "signal": 0.5}]
    assert [r["b_gated"] for r in B.gated(rows)] == [0.3, 0.3, 0.0]


# -- the measures ------------------------------------------------------------------------------


def row(ticker, e, b, q=1, year_=2022, signal=0.0):
    return {"ticker": ticker, "error": e, "b": b, "signal": signal,
            "period_end": f"{year_}-{3 * q:02d}-28"}  # fmt: skip


def test_a_constant_miss_is_removed_in_full():
    rows = [row("A", 0.1, 0.1, q) for q in (1, 2, 3, 4)]
    m = B.measures(rows, draws=200)
    assert m.skill[0] == pytest.approx(1.0) and m.skill[1] == pytest.approx([1.0, 1.0])
    assert m.rmse_skill[0] == pytest.approx(1.0)


def test_no_correction_gives_skill_zero_and_an_interval_of_zero():
    rows = [row("A", e, 0.0, q) for q, e in zip((1, 2, 3, 4), (0.1, -0.2, 0.3, 0.05), strict=True)]
    m = B.measures(rows, draws=200)
    assert m.skill[0] == 0.0 and m.skill[1] == [0.0, 0.0]


def test_skill_sums_over_rows_not_company_means():
    rows = [row("A", 1.0, 1.0), row("B", 0.1, -0.1), row("B", 0.1, -0.1), row("B", 0.1, -0.1)]
    # rows: 1 − (0 + 3·0.2) / (1 + 3·0.1) = 1 − 0.6/1.3; company means: (1 + (−1)) / 2 = 0
    assert B.skill_point(rows) == pytest.approx(1 - 0.6 / 1.3)
    m = B.measures(rows, draws=50)
    assert B.verdict(rows, m).company_mean == pytest.approx(0.0)


def test_the_slope_is_one_when_the_miss_follows_b_and_zero_when_it_does_not():
    rows = [row("A", b, b, q) for q, b in zip((1, 2, 3, 4), (0.1, -0.2, 0.3, 0.0), strict=True)]
    assert B.slope_point(rows) == pytest.approx(1.0)
    flat = [row("A", 0.05, b, q) for q, b in zip((1, 2, 3, 4), (0.1, -0.2, 0.3, 0.0), strict=True)]
    assert B.slope_point(flat) == pytest.approx(0.0)
    f = B.Frame.of(rows, draws=100)
    d = B.slope_draws(f, rows)
    assert np.allclose(d[~np.isnan(d)], 1.0)


def test_the_bootstrap_draws_whole_calendar_quarters():
    rows = [row("A", 0.1, 0.1, 1), row("B", 0.1, 0.1, 1), row("A", 0.2, -0.2, 2)]
    f = B.Frame.of(rows, draws=500)
    assert f.keys == [(2022, 1), (2022, 2)]
    values = set(np.round(B.skill_draws(f, rows), 9))
    # only Q1 (1), only Q2 (−1) or both (1 − 0.4/0.4 = 0)
    assert values <= {1.0, -1.0, 0.0}


def test_the_verdict_needs_the_point_the_lower_end_and_every_company_left_out():
    good = [row(t, 0.1, 0.1, q) for t in "ABC" for q in (1, 2, 3, 4)]
    m = B.measures(good, draws=200)
    assert B.verdict(good, m).helped
    # C alone carries the skill: left out, the others are made worse
    carried = [row(t, 0.1, -0.1, q) for t in "AB" for q in (1, 2, 3, 4)]
    carried += [row("C", 5.0, 5.0, q) for q in (1, 2, 3, 4)]
    m = B.measures(carried, draws=200)
    assert holds_point(m) and not B.verdict(carried, m).helped
    assert B.verdict(carried, m).leave_one_out["C"] < 0
    assert not B.holds(0.1, [-0.01, 0.2]) and not B.holds(-0.1, [0.01, 0.2])


def holds_point(m):
    return m.skill[0] > 0


def test_no_rows_give_no_numbers():
    m = B.measures([], draws=20)
    assert m.n_rows == 0 and m.skill == (None, None) and m.gate_share is None
    assert not B.verdict([], m).helped


# -- labelling and the real run ------------------------------------------------------------------


def test_a_row_never_sees_its_own_quarter_and_flagged_scored_rows_are_left_out():
    hist = year([0.1, 0.1, 0.1, 0.1, 0.9])  # the fifth quarter is filed 2022-04-26
    scored = [
        {"origin_id": "o1", "ticker": "TST", "origin_date": "2022-03-01", "period": "FY2022Q1",
         "item": "revenue", "horizon": 1, "error": 0.9, "period_end": "2022-03-31"},
        {"origin_id": "o2", "ticker": "TST", "origin_date": "2022-03-01", "period": "FY2022Q2",
         "item": "revenue", "horizon": 2, "error": 0.2, "period_end": "2022-06-30"},
    ]  # fmt: skip
    rows, left = B.label(scored, hist, {"TST": {}}, {"TST": None},
                         {"TST": {("o2", "FY2022Q2", "revenue")}})  # fmt: skip
    assert [r["b"] for r in rows] == [pytest.approx(0.1)]  # not the 0.9 of its own quarter
    assert left == {("TST", "revenue", "scored_basis_change"): 1}
    short, left = B.label(scored[:1], hist[:3], {"TST": {}}, {"TST": None}, {"TST": set()})
    assert short == [] and left == {("TST", "revenue", "history"): 1}


def test_the_report_renders_every_number():
    rows = [row(t, 0.1, 0.05, q, signal=0.9) for t in "AB" for q in (1, 2, 3, 4)]
    m = B.measures(rows, draws=50)
    check = B.Check(
        date(2026, 11, 2), "abcdef0123456789",
        {"revenue": {"h1": m, "verdict": B.verdict(rows, m), "horizons": {"2": m, "all": m},
                     "without_apple": m, "by_company": {"A": m}}},
        {"revenue": {"A": {"gap": 3}}}, {"revenue": {"A": 4}},
    )  # fmt: skip
    text = B.render(check)
    assert "the correction would have helped" in text and "abcdef012345" in text
    assert "+50.0%" in text and "gap 3" in text and "| A | 4 |" in text
    assert "| horizon 1 (judged) | 8 | 4 |" in text and "100%" in text


def test_the_command_takes_its_flags():
    from domains.evaluation import __main__ as cli

    args = cli.build_parser().parse_args(["ranges", "bias-check", "--out", "x.md"])
    assert (args.out, args.func) == (Path("x.md"), cli.cmd_ranges_bias_check)


def test_a_real_run_on_a_small_database_writes_nothing(company, monkeypatch):
    monkeypatch.setattr(RN, "basis_flag_dates", lambda conn, ticker, on: {})
    # five consecutive quarters, each forecast once a quarter ahead, revenue 2% above forecast
    for i, (fy, q) in enumerate([(2020, 3), (2020, 4), (2021, 1), (2021, 2), (2021, 3)]):
        origin = date(2020, 6 + 3 * i, 1) if i < 3 else date(2021, 3 * i - 6, 1)
        filed = date.fromordinal(origin.toordinal() + 80)
        add_origin(company, "TST", origin, [
            {"h": 1, "period": f"FY{fy}Q{q}", "period_end": filed.isoformat(),
             "filed": filed, "actual_rev": 102.0, "actual_ebit": 10.5}])  # fmt: skip
    before = company.total_changes
    out = B.run_check(company, draws=50)
    assert company.total_changes == before
    assert out.measured_to == max(p.filed_at for p in R.load_pairs(company))
    m = out.items["revenue"]["h1"]
    assert m.n_rows >= 1 and m.skill[0] == pytest.approx(1.0)
    assert math.isclose(out.items["revenue"]["by_company"]["TST"].skill[0], 1.0)
    assert "## revenue" in B.render(out)
