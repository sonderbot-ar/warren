"""Backlog #799 item 2: why the scaled range covers better during a streak (a report only)."""

import math
from datetime import date, timedelta
from pathlib import Path

import pytest

from domains.evaluation import ranges as R
from domains.evaluation import run_ranges as RN
from domains.evaluation import streak as ST
from domains.evaluation import streak_why as W
from tests.evaluation.test_run_ranges import add_origin


def band(subject, horizon=1, item="revenue", p10=90.0, p90=110.0, actual=100.0, **kw):
    return {"subject_id": subject, "horizon": horizon, "item": item, "p10": p10, "p90": p90,
            "actual": actual, **kw}  # fmt: skip


def row(ticker, on, k, q, scaled_in=True, pooled_in=True, w=0.0, horizon=1):
    """A labelled, paired row in calendar quarter `q` of 2022."""
    return {"ticker": ticker, "on": on, "k": k, "horizon": horizon, "w": w,
            "period_end": f"2022-{3 * q:02d}-28", "actual": 100.0,
            "p10": 90.0 if scaled_in else 101.0, "p90": 110.0,
            "pooled_inside": pooled_in}  # fmt: skip


# -- pairing ------------------------------------------------------------------------------------


def test_a_scaled_row_is_paired_with_its_own_subjects_pooled_row():
    scaled = [band("a", p10=80, p90=120), band("b", p10=95, p90=105)]
    pooled = [band("b", p10=90, p90=110), band("a", p10=90, p90=110, actual=100)]
    out = W.pair(scaled, pooled)
    assert out[0]["w"] == pytest.approx(math.log(40 / 20))
    assert out[1]["w"] == pytest.approx(math.log(10 / 20))
    assert out[1]["pooled_inside"] is True


def test_a_missing_partner_or_a_zero_width_raises():
    with pytest.raises(W.PairingError, match="no pooled row"):
        W.pair([band("a")], [band("a", horizon=2)])
    with pytest.raises(W.PairingError, match="zero width"):
        W.pair([band("a")], [band("a", p10=100, p90=100)])


def test_a_fallback_row_has_w_zero():
    (r,) = W.pair([band("a", p10=50, p90=150, fallback=True)], [band("a")])
    assert r["w"] == 0.0


# -- within-company differences --------------------------------------------------------------


def test_the_difference_ignores_a_company_with_one_group_and_weights_by_the_named_group():
    a = [row("A", True, 4, 1, scaled_in=False)] + [row("B", True, 4, 1)] * 3
    b = [row("A", False, 0, 1)] * 2 + [row("C", False, 0, 1)]
    f = W.Frame.of(a + b, draws=50)
    # only A has both: off (b) all inside, on (a) none: 1.0, weighted by A alone
    assert f.point(b, a, W.inside, "b") == pytest.approx(1.0)
    a2 = a + [row("C", True, 4, 1)]  # C now has both, inside both: difference 0, weight 1
    assert f.point(b, a2, W.inside, "b") == pytest.approx(1 / 2)  # (1·1 + 1·0) / 2
    assert f.point(b, a2, W.inside, "a") == pytest.approx((2 * 1 + 1 * 0) / 3)


def test_with_the_same_band_twice_the_gap_is_zero_and_so_is_its_interval():
    rows = [row(t, i % 2 == 0, 4 if i % 2 else 1, q, scaled_in=(i + q) % 3 > 0,
                pooled_in=(i + q) % 3 > 0) for t in "AB" for q in (1, 2, 3, 4)
            for i in range(4)]  # fmt: skip
    m = W.measures(rows, draws=200)
    assert m.gap[0] == 0 and m.gap[1] == [0.0, 0.0]
    assert not m.explains


def test_a_pooled_band_that_misses_off_and_holds_on_gives_the_expected_gap():
    on = [row(t, True, 4, q, scaled_in=True, pooled_in=True, w=0.3) for t in "AB" for q in (1, 2)]
    off = [row(t, False, 1, q, scaled_in=False, pooled_in=True, w=-0.2) for t in "AB"
           for q in (1, 2)]  # fmt: skip
    m = W.measures(on + off, draws=200)
    assert m.d_scaled[0] == pytest.approx(-1.0)  # scaled: off 0, on 1
    assert m.d_pooled[0] == pytest.approx(0.0)  # pooled holds both
    assert m.gap[0] == pytest.approx(1.0) and m.gap[1][0] > 0
    assert m.q1[0] == pytest.approx(0.5) and m.q1[1][0] > 0
    assert m.explains
    # early (k 1) all outside the scaled band, late (k 4) all inside
    assert m.q3_scaled[0] == pytest.approx(1.0) and m.learns_late


def test_the_groups_split_as_fixed():
    rows = [row("A", False, k, 1) for k in (None, 0, 1, 2, 3, 4, 5)]
    m = W.measures(rows, draws=10)
    assert {g: m.groups[g]["n"] for g in ("early", "late", "k_unknown_or_0")} == {
        "early": 3, "late": 2, "k_unknown_or_0": 2}  # fmt: skip


def test_a_verdict_needs_the_point_and_the_lower_end_above_zero():
    assert W.holds(0.1, [0.01, 0.2])
    assert not W.holds(0.1, [-0.01, 0.2])
    assert not W.holds(-0.1, [0.01, 0.2])  # cannot happen, but the point counts
    assert not W.holds(None, None) and not W.holds(0.1, None)


def test_no_rows_give_no_numbers():
    m = W.measures([], draws=10)
    assert m.q1 == (None, None) and m.gap == (None, None) and not m.explains


# -- run position -------------------------------------------------------------------------------


def h1(period, error, filed, item="revenue", origin=None):
    return ST.H1Row(origin or f"AAA_{period}", "AAA", item, period, filed, error, "ok")


SEQ = ["FY2023Q3", "FY2023Q4", "FY2024Q1", "FY2024Q2", "FY2024Q3", "FY2024Q4"]


def filed(i):
    return date(2023, 11, 1) + timedelta(days=91 * i)


def test_the_run_position_is_counted_from_the_scored_quarter_not_from_the_origin():
    errs = [0.02, -0.01, -0.01, -0.01, -0.01, 0.03]
    rows = [h1(p, e, filed(i)) for i, (p, e) in enumerate(zip(SEQ, errs, strict=True))]
    assert W.run_position(rows, "AAA", "revenue", "FY2023Q4", {}, None) == (1, "sign")
    assert W.run_position(rows, "AAA", "revenue", "FY2024Q3", {}, None) == (4, "sign")
    assert W.run_position(rows, "AAA", "revenue", "FY2024Q4", {}, None) == (1, "sign")
    assert W.run_position(rows, "AAA", "revenue", "FY2025Q1", {}, None) == (
        None, "no_quarter_1_row")  # fmt: skip


def test_a_flag_dated_after_the_quarters_filing_is_not_read():
    rows = [h1(p, -0.01, filed(i)) for i, p in enumerate(SEQ[:5])]
    key = ("AAA_FY2024Q1", "FY2024Q1", "revenue")
    late = {key: filed(4) + timedelta(days=1)}
    assert W.run_position(rows, "AAA", "revenue", "FY2024Q3", late, None) == (5, "history")
    early = {key: filed(2)}
    assert W.run_position(rows, "AAA", "revenue", "FY2024Q3", early, None) == (2, "basis_change")


def test_history_cut_is_never_counted_as_a_run():
    rows = [h1(p, -0.01, filed(i)) for i, p in enumerate(SEQ)]
    assert W.run_position(rows, "AAA", "revenue", "FY2024Q4", {}, filed(0)) == (0, "history_cut")


# -- report, command and the database -----------------------------------------------------------


def test_the_report_renders_every_number():
    on = [row(t, True, 4, q, w=0.3) for t in "AB" for q in (1, 2)]
    off = [row(t, False, 1, q, scaled_in=False, w=-0.2) for t in "AB" for q in (1, 2)]
    m = W.measures(on + off, draws=50)
    items = {item: {"all": m, "without_fallback": m, "without_apple": m, "horizon_1": m,
                    "by_company": {"A": m}} for item in ST.ITEMS}  # fmt: skip
    origin_n = {item: {"n ≥ 4": {"n": 4, "scaled": 1.0, "pooled": 1.0}} for item in ST.ITEMS}
    text = W.render(W.Why(date(2026, 11, 2), "abcdef0123456789", items, origin_n,
                          {item: {"basis_change": 3} for item in ST.ITEMS}))  # fmt: skip
    assert "## revenue" in text and "## ebit" in text
    assert "+0.500 (×1.65)" in text  # Q1
    assert "+100.0 pts" in text  # G and Q3
    assert "basis_change 3" in text and "abcdef012345" in text
    assert "| all | 8 | 2 |" in text


def test_the_command_takes_its_flags():
    from domains.evaluation import __main__ as cli

    args = cli.build_parser().parse_args(["ranges", "streak-why", "--out", "x.md"])
    assert (args.out, args.func) == (Path("x.md"), cli.cmd_ranges_streak_why)


def test_a_real_run_on_a_small_database_writes_nothing(company, monkeypatch):
    # synthetic origins have no stored run to read flags from; flags are tested above
    monkeypatch.setattr(RN, "basis_flag_dates", lambda conn, ticker, on: {})
    for i in range(25):
        rev = 100.0 * math.exp(0.01 * ((i % 5) - 2))
        add_origin(company, "OTH", date(2020, 1, 1) + timedelta(days=i), [
            {"h": 1, "period": f"FY2019Q{i % 4 + 1}", "period_end": "2020-03-31",
             "filed": date(2020, 6, 1), "actual_rev": rev,
             "actual_ebit": 10.0 + 0.2 * (i % 3)}])  # fmt: skip
    add_origin(company, "TST", date(2021, 2, 1), [
        {"h": 1, "period": "FY2021Q1", "period_end": "2021-03-31", "filed": date(2021, 4, 30),
         "actual_rev": 101.0, "actual_ebit": 10.0}])  # fmt: skip
    RN.forget_kept_rows()
    before = company.total_changes
    out = W.run_why(company, n=500)
    assert company.total_changes == before
    assert out.measured_to == max(p.filed_at for p in R.load_pairs(company))
    m = out.items["revenue"]["all"]
    assert m.n_rows == 1 and m.groups["early"]["n"] == 1  # TST's quarter: a run of one
    assert out.items["revenue"]["all"].groups["on"]["fallback"] == 0
    assert "## revenue" in W.render(out)
