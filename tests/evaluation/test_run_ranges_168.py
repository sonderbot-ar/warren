"""Backlog #168: per-quarter counts, a bound for an all-or-nothing record, what-if paths, and the
note-code catalogue of `run_ranges`."""

import ast
from datetime import date
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domains.analysis.coded import RANGE_NOTE_CODES
from domains.analysis.whatif import Change, revalue
from domains.evaluation import ranges as R
from domains.evaluation import ranges_report as RR
from domains.evaluation import run_ranges as RN
from domains.evaluation.harness import EvaluationError
from tests.evaluation.conftest import CHOICES
from tests.evaluation.test_run_ranges import N, cell, history, quarter_rows, row

D = date(2021, 6, 1)
TODAY = date(2020, 6, 30)


@pytest.fixture
def run(company):
    """A stored baseline run on 2019-05-01 (the origin `test_run_ranges` builds)."""
    assert R.build_origin(company, "TST", date(2019, 5, 1), TODAY, CHOICES, TODAY) == "built"
    return company.execute("SELECT run_id FROM forecast_origins").fetchone()["run_id"]


# -- Step 1: counts per quarter ahead ---------------------------------------------------------


def with_horizons(rows):
    """Spread rows over horizons 1, 2, 3, 4, 1, 2, …"""
    return [r | {"horizon": i % 4 + 1} for i, r in enumerate(rows)]


def test_the_counts_per_quarter_ahead_sum_to_the_cells():
    rows = with_horizons(quarter_rows("AAA", 16))
    rows[1] = rows[1] | {"actual": 200.0}  # horizon 2, above
    rows[6] = rows[6] | {"actual": 50.0}  # horizon 3, below
    c = cell(RN.coverage_cells(rows, "AAA", D))
    assert [h["horizon"] for h in c.by_horizon] == [1, 2, 3, 4]
    for key in ("inside", "below", "above", "n"):
        assert sum(h[key] for h in c.by_horizon) == getattr(c, key)
    h2, h3 = c.by_horizon[1], c.by_horizon[2]
    assert (h2["inside"], h2["above"], h2["n"], h2["share"]) == (3, 1, 4, 0.75)
    assert (h3["inside"], h3["below"], h3["n_quarters"]) == (3, 1, 4)
    assert set(c.by_horizon[0]) == {"horizon", "inside", "below", "above", "n", "n_quarters",
                                    "share"}  # fmt: skip


def test_a_quarter_ahead_with_no_rows_has_zeros_and_no_share():
    rows = [r | {"horizon": 2} for r in quarter_rows("AAA", 12)]
    c = cell(RN.coverage_cells(rows, "AAA", D))
    assert c.by_horizon[1]["n"] == 12
    for h in (0, 2, 3):
        assert c.by_horizon[h] == {"horizon": h + 1, "inside": 0, "below": 0, "above": 0, "n": 0,
                                   "n_quarters": 0, "share": None}  # fmt: skip


def test_unscored_rows_are_not_counted_per_quarter():
    rows = quarter_rows("AAA", 12) + [row("AAA", "X", "2019-03-28") | {"status": "no_history"}]
    c = cell(RN.coverage_cells(rows, "AAA", D))
    assert c.by_horizon[0]["n"] == c.by_horizon[0]["n_quarters"] == 12


# -- Step 2: the all-or-nothing bound ---------------------------------------------------------


@pytest.mark.parametrize(
    ("k", "low"),
    [(1, 0.05), (12, 0.7790778080544442), (14, 0.8073638243498646), (30, 0.9049661471446958)],
)
def test_the_exact_bound(k, low):
    assert RR.all_or_none_bound(k, True) == (pytest.approx(low, abs=1e-12), 1.0)
    assert RR.all_or_none_bound(k, False) == (0.0, pytest.approx(1 - low, abs=1e-12))


def test_no_bound_without_a_trial():
    with pytest.raises(ValueError):
        RR.all_or_none_bound(0, True)


@given(st.integers(1, 500))
def test_the_low_end_rises_with_k_and_stays_inside_0_1(k):
    low, high = RR.all_or_none_bound(k, True)
    assert 0 < low < 1 and high == 1.0
    assert RR.all_or_none_bound(k + 1, True)[0] > low


def test_all_inside_sets_the_bound_and_the_note():
    c = cell(RN.coverage_cells(quarter_rows("AAA", 14), "AAA", D))
    assert c.interval == [1.0, 1.0]  # the bootstrap's, unchanged
    low = 0.05 ** (1 / 14)
    assert c.bound == [pytest.approx(low), 1.0]
    (note,) = [n for n in c.notes if n.code == "all_or_none"]
    assert note.params == {"side": "inside", "n_calendar_quarters": 14, "low": c.bound[0],
                           "high": 1.0, "n_blocks": 4, "target_in_blocks": True}  # fmt: skip
    assert "as low as 81%" in note.text and "independent" in note.text
    assert c.verdict == "too_wide"  # the share's, still


def test_all_outside_sets_the_bound_and_the_note():
    c = cell(RN.coverage_cells(quarter_rows("AAA", 14, inside=False), "AAA", D))
    assert c.bound == [0.0, pytest.approx(1 - 0.05 ** (1 / 14))]
    (note,) = [n for n in c.notes if n.code == "all_or_none"]
    assert note.params["side"] == "outside" and "as high as 19%" in note.text
    assert c.verdict == "too_narrow" and c.target_in_interval is False


def test_one_row_outside_leaves_the_bootstrap_alone():
    rows = quarter_rows("AAA", 14)
    rows[3] = row("AAA", "FY2018Q4", "2018-12-28", inside=False)
    c = cell(RN.coverage_cells(rows, "AAA", D))
    assert c.bound is None and "all_or_none" not in [n.code for n in c.notes]


def test_the_target_is_read_against_the_bound_at_12_and_14_quarters():
    # 0.05^(1/12) = 0.779 ≤ 0.80: an 80% range is not ruled out; 0.05^(1/14) = 0.807 > 0.80
    assert cell(RN.coverage_cells(quarter_rows("AAA", 12), "AAA", D)).target_in_interval is True
    assert cell(RN.coverage_cells(quarter_rows("AAA", 14), "AAA", D)).target_in_interval is False


def test_differs_from_all_reads_the_bound():
    # every company's share, 13 of 14 (0.93), lies inside AAA's bound at 12 quarters (0.78–1)
    # but outside its bootstrap interval [1, 1]
    rows = quarter_rows("AAA", 12)
    rows += [row("CCC", f"FY2025Q{q}", f"2025-{q * 3:02d}-28", inside=q > 1) for q in (1, 2)]
    c = cell(RN.coverage_cells(rows, "AAA", D), scope="company")
    assert c.interval == [1.0, 1.0] and c.bound is not None
    assert c.differs_from_all is False
    far = quarter_rows("AAA", 12) + quarter_rows("BBB", 12, inside=False)
    assert cell(RN.coverage_cells(far, "AAA", D), scope="company").differs_from_all is True


def test_an_unjudged_cell_has_no_bound():
    c = cell(RN.coverage_cells(quarter_rows("AAA", 11), "AAA", D))
    assert c.missing.code == "few_scored" and c.bound is None and c.target_in_interval is None


# -- Step 3: what-if paths --------------------------------------------------------------------


def path_note(conn, run_id):
    notes = [n for n in RN.run_ranges(conn, run_id, N).notes if n.code == "path_not_baseline"]
    return notes[0] if notes else None


def periods(conn, run_id):
    return RN.run_ranges(conn, run_id, N).quarters


def test_a_margin_what_if_names_ebit_in_every_changed_quarter(company, run):
    child = revalue(company, run, [Change("operating_margin", delta=-0.01)]).run_id
    note = path_note(company, child)
    labels = [q.period for q in periods(company, run)[:4]]
    want = [{"period": p, "items": ["ebit"]} for p in labels]
    assert note.params == {"parent_run_id": run, "changed": want}
    assert run in note.text and labels[0] in note.text


def test_one_quarters_growth_names_revenue_and_ebit_there_only(company, run):
    labels = [q.period for q in periods(company, run)]
    child = revalue(company, run, [Change("revenue_growth", delta=0.02, period=labels[1])]).run_id
    assert path_note(company, child).params["changed"] == [
        {"period": labels[1], "items": ["revenue", "ebit"]}
    ]


def test_a_change_after_quarter_4_or_to_rates_gets_no_note(company, run):
    labels = [q.period for q in periods(company, run)]
    late = revalue(company, run, [Change("operating_margin", delta=0.01, period=labels[5])])
    rate = revalue(company, run, [Change("beta", value=1.5)])
    assert path_note(company, late.run_id) is None
    assert path_note(company, rate.run_id) is None
    assert path_note(company, run) is None


def test_a_what_if_of_a_what_if_is_refused(company, run):
    child = revalue(company, run, [Change("operating_margin", delta=-0.01)]).run_id
    company.execute("UPDATE runs SET parent_run_id = ? WHERE run_id = ?", (child, run))
    company.execute("UPDATE runs SET parent_run_id = NULL WHERE run_id = ?", (child,))
    grandchild = revalue(company, child, [Change("beta", value=1.5)]).run_id
    company.execute("UPDATE runs SET parent_run_id = ? WHERE run_id = ?", (run, child))
    with pytest.raises(EvaluationError, match="itself a what-if"):
        RN.path_note(company, grandchild)


def test_a_what_if_range_is_still_built_on_its_own_path(company, run):
    child = revalue(company, run, [Change("operating_margin", delta=-0.01)]).run_id
    history(company, "TST", filed=date(2019, 4, 1))  # 25 misses known by the run's date
    out, base = RN.run_ranges(company, child, N), RN.run_ranges(company, run, N)
    assert out.basis == "baseline"
    got, was = out.quarters[0].bands[0], base.quarters[0].bands[0]
    assert got.revenue is not None and got.n_errors == was.n_errors
    # the same misses on the child's lower EBIT: its band sits lower
    assert got.ebit["p50"] < was.ebit["p50"]


# -- Step 3: the own pool's minimum, and the code catalogue -----------------------------------


def test_11_own_misses_are_no_history_and_12_are_a_band():
    from tests.evaluation.test_run_ranges import pairs_of

    forecasts = {1: (100.0, 10.0)}
    pooled = pairs_of(20, "BBB", start=100)
    for count, ok in ((11, False), (12, True)):
        pairs = pooled + pairs_of(count, "AAA")
        own = RN.bands(forecasts, pairs, D, "AAA", "s", N)[1][1]
        assert own.pool == "own" and (own.revenue is not None) is ok
        assert (own.missing is None) is ok
        if not ok:
            assert own.missing.params == {"horizon": 1, "pool": "own", "n_errors": 11,
                                          "min_errors": R.MIN_ERRORS["own"]}  # fmt: skip


def _codes(path: Path) -> set[str]:
    """Every string literal passed first to `Coded(...)` in a file."""
    out = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "Coded":
            first = node.args[0] if node.args else None
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                out.add(first.value)
    return out


def test_every_code_run_ranges_can_give_is_in_the_catalogue():
    root = Path(RN.__file__).parent
    codes = _codes(root / "run_ranges.py") | _codes(root / "streak.py")
    assert {"all_or_none", "path_not_baseline", "horizons_pooled"} <= codes
    assert codes <= RANGE_NOTE_CODES, codes - RANGE_NOTE_CODES
