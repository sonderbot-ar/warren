"""Backlog #785 item 5 part 1: the scaled range on any run, beside the pooled one."""

import json
import math
from datetime import date, timedelta

import numpy as np
import pytest

from domains.evaluation import __main__ as cli
from domains.evaluation import ranges as R
from domains.evaluation import run_ranges as RN
from domains.evaluation import scaled_ranges as S
from tests.evaluation.conftest import CHOICES
from tests.evaluation.test_run_ranges import add_origin, pair, pairs_of, quarter_rows

N = 500
ON = date(2020, 3, 1)
FC = {1: (100.0, 10.0)}


def scaled_pairs(own=15, others=25, ticker="AAA", other="BBB"):
    """`own` pairs of the run's company and `others` of a second, each on its own quarter, so both
    have a scale (12 pairs on 8 quarters) when the counts allow."""
    return pairs_of(own, ticker) + pairs_of(others, other, start=100)


def third(bands):
    (b,) = [b for b in bands if b.pool == "scaled"]
    return b


def codes(band):
    return [n.code for n in band.notes]


# -- the band -----------------------------------------------------------------------------------


def test_without_the_flag_nothing_changes_and_there_are_two_bands():
    pairs = scaled_pairs()
    plain = RN.bands(FC, pairs, ON, "AAA", "r", N)
    assert [b.pool for b in plain[1]] == ["pooled", "own"]
    assert all(b.kind is None and b.scale is None for b in plain[1])
    with_scaled = RN.bands(FC, pairs, ON, "AAA", "r", N, scaled=True)
    assert [b.pool for b in with_scaled[1]] == ["pooled", "own", "scaled"]
    assert with_scaled[1][:2] == plain[1]  # narrow misses: no very-wide note either


def test_the_scaled_band_equals_scaled_ranges_with_the_run_seed():
    pairs = scaled_pairs()
    b = third(RN.bands(FC, pairs, ON, "AAA", "run1", N, scaled=True)[1])
    seed = R.range_seed("run1:baseline", "scaled")
    want = S.scaled_ranges(R.constant_samples(FC, N), pairs, ON, "AAA", seed, N)[1]
    assert b.kind == "scaled" and b.method == "rescaled_misses" and b.missing is None
    assert b.revenue == dict(zip(RN.KEYS, want.range.revenue, strict=True))
    assert b.ebit == dict(zip(RN.KEYS, want.range.ebit, strict=True))
    assert (b.n_errors, b.n_quarters) == (want.range.n_errors, want.range.n_quarters) == (40, 40)


def test_the_scale_carries_both_units_and_the_typical_miss_both_ways():
    b = third(RN.bands(FC, scaled_pairs(), ON, "AAA", "r", N, scaled=True)[1])
    rev, ebit = b.scale["revenue"], b.scale["ebit"]
    assert rev["unit"] == "log_ratio" and rev["typical_unit"] == "share_of_forecast"
    assert rev["value"] == pytest.approx(0.01) and rev["floor"] == 0.01
    assert rev["typical_up"] == pytest.approx(math.expm1(rev["value"]))
    assert rev["typical_down"] == pytest.approx(-math.expm1(-rev["value"]))
    assert rev["typical_down"] < rev["typical_up"]
    assert (rev["n_pairs"], rev["n_quarters"]) == (15, 15)
    assert ebit["unit"] == ebit["typical_unit"] == "margin_fraction"
    assert ebit["typical_up"] == ebit["typical_down"] == ebit["value"]


def test_the_floor_note_fires_under_the_floor_and_not_at_it():
    # revenue misses: median |e| 0.01, exactly the floor; EBIT: 0.001, under 0.005
    b = third(RN.bands(FC, scaled_pairs(), ON, "AAA", "r", N, scaled=True)[1])
    assert b.scale["revenue"]["at_floor"] is False
    assert b.scale["ebit"]["at_floor"] is True and b.scale["ebit"]["value"] == 0.005
    (note,) = [n for n in b.notes if n.code == "scale_at_floor"]
    assert note.params == {"item": "ebit", "horizon": 1, "floor_up": 0.005, "floor_down": 0.005,
                           "raw_up": pytest.approx(0.001), "raw_down": pytest.approx(0.001),
                           "typical_unit": "margin_fraction"}  # fmt: skip


def test_a_walmart_like_ebit_floor_reads_as_half_a_margin_point():
    up, down = RN.typical("ebit", S.FLOOR["ebit"])
    assert up == down == 0.005


@pytest.mark.parametrize(
    "pairs, reason",
    [
        (pairs_of(11) + pairs_of(25, "BBB", start=100), "own_pairs"),
        # 12 own pairs on 7 quarters
        ([pair(1, date(2020, 1, 1), 0.01 * (i % 3 - 1), 0.0, "AAA", i % 7) for i in range(12)]
         + pairs_of(25, "BBB", start=100), "own_quarters"),
        # the company has a scale, the others none: 12 rescaled pairs, under 20
        (pairs_of(12) + pairs_of(10, "BBB", start=100), "pool"),
    ],
)  # fmt: skip
def test_without_a_scaled_range_it_falls_back_to_the_pooled_band(pairs, reason):
    pooled, _, b = RN.bands(FC, pairs, ON, "AAA", "r", N, scaled=True)[1]
    assert pooled.missing is None
    assert b.kind == "pooled" and b.scale is None and b.missing is None
    assert (b.revenue, b.ebit, b.n_errors, b.n_quarters) == (
        pooled.revenue, pooled.ebit, pooled.n_errors, pooled.n_quarters)  # fmt: skip
    note = b.notes[0]
    assert note.code == "scale_not_yet" and note.params["reason"] == reason
    own = [p for p in pairs if p.ticker == "AAA"]
    assert note.params["n_own_pairs"] == len(own)
    assert note.params["n_own_quarters"] == len({p.period for p in own})
    assert (note.params["min_own_pairs"], note.params["min_own_quarters"]) == (12, 8)
    assert note.params["min_pool"] == 20
    assert "scale_not_yet" not in codes(pooled)  # the pooled band itself is untouched


def test_the_fallback_notes_params_are_exactly_these():
    pairs = pairs_of(11) + pairs_of(25, "BBB", start=100)
    b = third(RN.bands(FC, pairs, ON, "AAA", "r", N, scaled=True)[1])
    assert b.notes[0].params == {
        "horizon": 1, "reason": "own_pairs", "n_own_pairs": 11, "n_own_quarters": 11,
        "min_own_pairs": 12, "min_own_quarters": 8, "n_pool": 0, "min_pool": 20,
    }  # fmt: skip


def test_no_pooled_band_either_leaves_the_scaled_band_missing():
    pooled, _, b = RN.bands(FC, pairs_of(15), ON, "AAA", "r", N, scaled=True)[1]
    assert pooled.missing.code == "no_history"
    assert b.kind is None and b.missing.code == "no_history" and b.revenue is None
    assert "scale_not_yet" not in codes(b)


def test_kinds_can_differ_by_horizon_in_one_call():
    pairs = scaled_pairs() + pairs_of(25, "BBB", h=2, start=200)  # h2: no AAA misses
    got = RN.bands({1: (100.0, 10.0), 2: (100.0, 10.0)}, pairs, ON, "AAA", "r", N, scaled=True)
    assert third(got[1]).kind == "scaled"
    assert third(got[2]).kind == "pooled"
    assert third(got[2]).notes[0].params["reason"] == "own_pairs"


def test_shocked_samples_give_a_scaled_band_on_the_shocked_seed():
    pairs = scaled_pairs()
    rng = np.random.default_rng(3)
    samples = {1: (100.0 + rng.normal(0, 5, N), 10.0 + rng.normal(0, 1, N))}
    b = third(RN.bands(FC, pairs, ON, "AAA", "sim1", N, samples=samples, basis="shocked",
                       scaled=True)[1])  # fmt: skip
    want = S.scaled_ranges(samples, pairs, ON, "AAA", R.range_seed("sim1:shocked", "scaled"), N)
    assert b.revenue == dict(zip(RN.KEYS, want[1].range.revenue, strict=True))


# -- very wide ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "p90, centre, want",
    [(125.0, 100.0, 0.5), (124.99, 100.0, None), (200.0, 100.0, 1.25), (125.0, 0.0, None),
     (125.0, -5.0, None)],
)  # fmt: skip
def test_very_wide_at_half_the_centre_and_never_on_a_centre_at_or_below_zero(p90, centre, want):
    got = RN.very_wide({"p10": 75.0, "p50": 100.0, "p90": p90}, centre)
    assert got == (None if want is None else pytest.approx(want))
    assert RN.very_wide(None, 100.0) is None


def wide_pairs():
    """Misses of ±40% on both companies: every range is wide."""
    return [
        pair(1, date(2020, 1, 1), 0.2 * ((i % 5) - 2), 0.0, t, i)
        for t, start in (("AAA", 0), ("BBB", 100))
        for i in range(start, start + 20)
    ]


def test_every_band_gets_the_very_wide_note_on_revenue_only():
    bands = RN.bands(FC, wide_pairs(), ON, "AAA", "r", N, scaled=True)[1]
    for b in bands:
        (note,) = [n for n in b.notes if n.code == "range_very_wide"]
        assert note.params["item"] == "revenue" and note.params["threshold"] == 0.5
        assert note.params["centre"] == 100.0
        assert note.params["width_share"] == pytest.approx(
            (b.revenue["p90"] - b.revenue["p10"]) / 100.0)  # fmt: skip
    plain = RN.bands(FC, wide_pairs(), ON, "AAA", "r", N)[1]
    assert not any(n.code == "range_very_wide" for b in plain for n in b.notes)


def test_a_shocked_bands_very_wide_note_reads_the_samples_median():
    samples = {1: (np.full(N, 200.0), np.full(N, 20.0))}
    bands = RN.bands(FC, wide_pairs(), ON, "AAA", "s", N, samples=samples, basis="shocked",
                     scaled=True)[1]  # fmt: skip
    for b in bands:
        (note,) = [n for n in b.notes if n.code == "range_very_wide"]
        assert note.params["centre"] == 200.0


# -- the track record ---------------------------------------------------------------------------


def test_merged_rows_keep_scaled_rows_and_relabel_pooled_ones_where_none():
    pooled = [{"pool": "pooled", "horizon": h, "item": i, "status": "ok", "p10": 1.0}
              for h in (1, 2) for i in ("revenue", "ebit")]  # fmt: skip
    pooled += [{"pool": "own", "horizon": 1, "item": "revenue", "status": "ok", "p10": 9.0}]
    scaled = [{"pool": "scaled", "horizon": h, "item": i, "p10": 2.0 if h == 1 else None,
               "status": "ok" if h == 1 else "no_history", "scale": object(), "tail": {}}
              for h in (1, 2) for i in ("revenue", "ebit")]  # fmt: skip
    got = RN.merged_scaled_rows(scaled, pooled)
    assert [(r["pool"], r["horizon"], r["p10"], r["fallback"]) for r in got] == [
        ("scaled", 1, 2.0, False), ("scaled", 1, 2.0, False),
        ("scaled", 2, 1.0, True), ("scaled", 2, 1.0, True)]  # fmt: skip
    assert all("scale" not in r and "tail" not in r for r in got)


def test_scaled_cells_count_their_fallback_rows():
    rows = quarter_rows("AAA", 14, pool="scaled") + quarter_rows("BBB", 14, pool="scaled")
    for r in rows[:5]:
        r["fallback"] = True
    cells = RN.coverage_cells(rows, "AAA", date(2022, 6, 1), pools=("scaled",))
    by = {(c.scope, c.item): c for c in cells}
    assert by[("all", "revenue")].n_fallback == 5 and by[("company", "revenue")].n_fallback == 5
    assert by[("all", "ebit")].n_fallback == 0  # no ebit rows
    m9 = RN.coverage_cells(quarter_rows("AAA", 14), "AAA", date(2022, 6, 1))
    assert all(c.n_fallback is None for c in m9)


@pytest.fixture
def run(company):
    today = date(2020, 6, 30)
    assert R.build_origin(company, "TST", date(2019, 5, 1), today, CHOICES, today) == "built"
    return company.execute("SELECT run_id FROM forecast_origins").fetchone()["run_id"]


def test_a_run_with_the_flag_has_three_bands_on_every_quarter(company, run):
    out = RN.run_ranges(company, run, N, scaled=True)
    for q in out.quarters:
        assert [b.pool for b in q.bands] == ["pooled", "own", "scaled"]
        if q.horizon > 4:
            assert all(b.missing.code == "beyond_horizon" for b in q.bands)
    assert {c.pool for c in out.coverage} == {"pooled", "own", "scaled"}
    assert all(c.n_fallback is not None for c in out.coverage if c.pool == "scaled")
    plain = RN.run_ranges(company, run, N)
    assert [[b.pool for b in q.bands] for q in plain.quarters][0] == ["pooled", "own"]
    assert {c.pool for c in plain.coverage} == {"pooled", "own"}


def test_the_scaled_record_scores_an_origin_on_its_pooled_row_when_it_has_no_scale(company, run):
    # 25 origins of another company known early, then one TST origin scored in 2021
    for i in range(25):
        rev = 100.0 * math.exp(0.01 * ((i % 5) - 2))
        add_origin(company, "OTH", date(2020, 1, 1) + timedelta(days=i), [
            {"h": 1, "period": f"O{i}", "period_end": "2020-03-31", "filed": date(2020, 6, 1),
             "actual_rev": rev, "actual_ebit": 10.0}])  # fmt: skip
    add_origin(company, "TST", date(2021, 2, 1), [
        {"h": 1, "period": "T1", "period_end": "2021-03-31", "filed": date(2021, 4, 30),
         "actual_rev": 101.0, "actual_ebit": 10.0}])  # fmt: skip
    RN.forget_kept_rows()
    pairs = R.load_pairs(company)
    rows = RN.scored_origin_rows(company, date(2021, 6, 1), pairs, N, scaled=True)
    scaled = [r for r in rows if r["pool"] == "scaled"]
    pooled = [r for r in rows if r["pool"] == "pooled"]
    assert len(scaled) == len(pooled) == 2  # TST has no scale: both items fall back
    assert all(r["fallback"] for r in scaled)
    for s, p in zip(scaled, pooled, strict=True):
        assert (s["p10"], s["p90"]) == (p["p10"], p["p90"])
    again = RN.scored_origin_rows(company, date(2021, 6, 1), pairs, N, scaled=True)
    assert again == rows


def test_the_call_round_trips_through_json_and_the_command_takes_the_flag(company, run, capsys):
    out = RN.run_ranges(company, run, N, scaled=True)
    assert json.loads(json.dumps(out.to_dict())) == out.to_dict()
    assert "scaled pool (past misses of every company, resized to TST)" in RN.render(out)
    args = cli.build_parser().parse_args(["ranges", "run", "--run-id", run, "--scaled"])
    assert args.scaled is True


def test_a_run_with_the_flag_carries_a_streak_note_and_without_it_none(company, run):
    # backlog #785 part 2a: four quarters before the run's date, each forecast too high
    for i, (y, q) in enumerate([(2018, 1), (2018, 2), (2018, 3), (2018, 4)]):
        add_origin(company, "TST", date(2018, 1, 1) + timedelta(days=i), [
            {"h": 1, "period": f"FY{y}Q{q}", "period_end": f"{y}-{3 * q:02d}-28",
             "filed": date(2019, 2, 1), "actual_rev": 98.0, "actual_ebit": 10.0}])  # fmt: skip
    RN.forget_kept_rows()
    out = RN.run_ranges(company, run, N, scaled=True, coverage=False, check_basis=False)
    (note,) = [n for n in out.notes if n.code == "forecast_streak"]  # EBIT's miss is 0
    assert (note.params["item"], note.params["direction"], note.params["n_quarters"]) == (
        "revenue", "forecast_above", 4)  # fmt: skip
    assert (note.params["first_period"], note.params["last_period"]) == ("FY2018Q1", "FY2018Q4")
    assert note.params["basis_checked"] is False
    assert json.loads(json.dumps(out.to_dict()))["notes"][-1]["code"] == "forecast_streak"
    plain = RN.run_ranges(company, run, N, coverage=False, check_basis=False)
    assert all(n.code != "forecast_streak" for n in plain.notes)


def test_h1_rows_read_horizon_1_only_and_the_scaled_call_leaves_bands_and_cells(company, run):
    from domains.evaluation import streak as ST

    add_origin(company, "TST", date(2018, 3, 1), [
        {"h": 1, "period": "FY2018Q1", "period_end": "2018-03-28", "filed": date(2018, 5, 1),
         "actual_rev": 98.0, "actual_ebit": 10.0},
        {"h": 2, "period": "FY2018Q2", "period_end": "2018-06-28", "filed": date(2018, 8, 1),
         "actual_rev": 98.0, "actual_ebit": 10.0}])  # fmt: skip
    rows = ST.h1_rows(company, "TST")
    assert {r.period for r in rows if r.origin_id == "TST_2018-03-01"} == {"FY2018Q1"}
    assert all(r.ticker == "TST" for r in rows)
    RN.forget_kept_rows()
    with_scaled = RN.run_ranges(company, run, N, scaled=True, check_basis=False)
    plain = RN.run_ranges(company, run, N, check_basis=False)
    for a, b in zip(with_scaled.quarters, plain.quarters, strict=True):
        assert a.bands[:2] == b.bands
    assert [c for c in with_scaled.coverage if c.pool != "scaled"] == plain.coverage
