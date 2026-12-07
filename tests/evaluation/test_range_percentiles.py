"""Backlog #492: the ranges' percentiles and medians without a sort equal numpy's."""

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from domains.analysis import financial_math as fm
from domains.evaluation import ranges as R


def _bits(values) -> list[int]:
    return [int(np.float64(v).view(np.int64)) for v in values]


def _numpy(x, percentiles=R.PERCENTILES) -> tuple[float, ...]:
    return tuple(float(v) for v in np.percentile(x, percentiles))


def _baseline_draw(pool, n, seed, forecast=1000.0, ebit=150.0):
    """The baseline's samples as `ranges` builds them: one forecast, the pool's errors drawn."""
    rng = np.random.Generator(np.random.PCG64(seed))
    idx = rng.integers(0, len(pool), n)
    e = np.asarray(pool, dtype=float)[idx]
    revenue = fm.apply_revenue_error(np.full(n, forecast), e)
    margin = fm.apply_margin_error(np.full(n, ebit), e, revenue)
    return idx, revenue, margin


errors = st.floats(min_value=-0.5, max_value=0.5, allow_nan=False, allow_subnormal=False)


@settings(max_examples=300, deadline=None)
@given(
    pool=st.lists(errors, min_size=1, max_size=60),
    n=st.integers(min_value=1, max_value=400),
    seed=st.integers(min_value=0, max_value=2**32),
    percentiles=st.lists(
        st.floats(min_value=0, max_value=100, allow_nan=False), min_size=1, max_size=5
    ),
)
def test_equals_numpy_to_the_bit_on_random_draws(pool, n, seed, percentiles):
    idx, revenue, ebit = _baseline_draw(pool, n, seed)
    for x in (revenue, ebit):
        got = R.draw_percentiles(x, idx, len(pool), tuple(percentiles))
        assert _bits(got) == _bits(_numpy(x, percentiles))


@settings(max_examples=40, deadline=None)
@given(
    pool=st.lists(errors, min_size=20, max_size=600, unique=True),
    seed=st.integers(min_value=0, max_value=2**32),
)
def test_equals_numpy_at_the_real_sample_count(pool, seed):
    idx, revenue, ebit = _baseline_draw(pool, R.DEFAULT_SAMPLES, seed)
    for x in (revenue, ebit):
        assert _bits(R.draw_percentiles(x, idx, len(pool))) == _bits(_numpy(x))


def test_ties_between_pool_items_and_undrawn_items():
    pool = [0.01, 0.01, -0.02, 0.03, 0.0, 0.05]  # two items with one value; some never drawn
    idx = np.array([0, 1, 1, 2, 2, 2, 4, 0, 1, 4, 4])
    x = 100.0 * np.exp(np.asarray(pool)[idx])
    for q in [(0, 100), (10, 50, 90), (33.3, 66.7), (99.999,)]:
        assert _bits(R.draw_percentiles(x, idx, len(pool), q)) == _bits(_numpy(x, q))


def test_samples_that_differ_within_a_pool_item_go_to_numpy(monkeypatch):
    """Shocked samples: one pool item, many values. Must not use the counts."""
    rng = np.random.default_rng(492)
    idx = rng.integers(0, 30, 1000)
    x = rng.normal(100, 10, 1000) * np.exp(rng.normal(0, 0.05, 30))[idx]
    calls = []
    real = np.percentile
    monkeypatch.setattr(R.np, "percentile", lambda *a, **k: calls.append(1) or real(*a, **k))
    assert _bits(R.draw_percentiles(x, idx, 30)) == _bits(_numpy(x))
    assert calls


@pytest.mark.filterwarnings("ignore:invalid value encountered:RuntimeWarning")
@pytest.mark.parametrize("bad", [0.0, -0.0, np.nan, np.inf, -np.inf])
def test_a_zero_or_a_value_not_finite_goes_to_numpy(bad, monkeypatch):
    idx = np.array([0, 1, 2, 1, 0, 2, 2])
    values = np.array([5.0, bad, 7.0])
    x = values[idx]
    calls = []
    real = np.percentile
    monkeypatch.setattr(R.np, "percentile", lambda *a, **k: calls.append(1) or real(*a, **k))
    got = R.draw_percentiles(x, idx, 3)
    assert calls
    assert _bits(got) == _bits(_numpy(x))


def test_ranges_unchanged_against_the_old_percentile_call():
    """`ranges` on a baseline gives what `np.percentile` on the full samples gave before."""
    from datetime import date

    pairs = [
        R.ErrorPair(
            origin_id=f"o{i}",
            ticker="TST",
            horizon=1,
            period=f"2019Q{i % 4 + 1}",
            filed_at=date(2020, 1, 2),
            revenue=0.01 * ((i * 7) % 11 - 5),
            ebit=0.002 * ((i * 5) % 9 - 4),
        )
        for i in range(40)
    ]
    samples = R.constant_samples({1: (1000.0, 120.0)})
    got = R.ranges(samples, pairs, date(2021, 1, 1), "pooled", "TST", seed=7)[1]
    rng = np.random.Generator(np.random.PCG64(7))
    pool = R.known(pairs, date(2021, 1, 1), 1, "pooled", "TST")
    idx = rng.integers(0, len(pool), R.DEFAULT_SAMPLES)
    e_rev = np.array([p.revenue for p in pool])[idx]
    e_ebit = np.array([p.ebit for p in pool])[idx]
    revenue = fm.apply_revenue_error(np.full(R.DEFAULT_SAMPLES, 1000.0), e_rev)
    ebit = fm.apply_margin_error(np.full(R.DEFAULT_SAMPLES, 120.0), e_ebit, revenue)
    assert _bits(got.revenue) == _bits(_numpy(revenue))
    assert _bits(got.ebit) == _bits(_numpy(ebit))


@pytest.mark.parametrize("c", [1234.5678, -0.0, 0.0, 5e-324, 1e299, -7.25e12])
@pytest.mark.parametrize("n", [1, 2, 9999, 10000])
def test_median_of_one_repeated_number_equals_numpy(c, n):
    x = np.full(n, c)
    assert _bits([R.sample_median(x)]) == _bits([float(np.median(x))])


@pytest.mark.filterwarnings("ignore:invalid value encountered:RuntimeWarning")
@pytest.mark.parametrize(
    "x",
    [
        np.array([1.0, 2.0, 3.0, 4.0]),
        np.array([0.0, -0.0]),
        np.array([np.nan, np.nan]),
        np.array([np.inf, np.inf]),
        np.array([1e308, 1e308]),
        np.random.default_rng(492).normal(100, 5, 10000),
    ],
)
def test_median_of_anything_else_equals_numpy(x):
    want, got = float(np.median(x)), R.sample_median(x)
    assert _bits([got]) == _bits([want]) or (np.isnan(got) and np.isnan(want))


@pytest.mark.parametrize("q", [(150,), (-5,), (10, 101)])
def test_percentiles_outside_0_to_100_raise_as_numpy_does(q):
    idx = np.array([0, 1, 1])
    x = np.array([1.0, 2.0])[idx]
    with pytest.raises(ValueError, match="range"):
        R.draw_percentiles(x, idx, 2, q)


def test_no_samples_fails_as_numpy_does():
    with pytest.raises(IndexError):
        np.percentile(np.array([]), R.PERCENTILES)
    with pytest.raises(IndexError):
        R.draw_percentiles(np.array([]), np.array([], dtype=np.intp), 3)


# -- backlog #770: only a one-dimensional float64 array takes the fast paths ------------------

OTHER_TYPES = [np.float32, np.float16, np.int64, np.int32, np.uint8]


def _other(dtype, n):
    """n samples of three repeated values, as the baseline draws them, in another type."""
    idx = np.arange(n) % 3
    return idx, np.array([7, 3, 5])[idx].astype(dtype)


@pytest.mark.parametrize("dtype", OTHER_TYPES)
@pytest.mark.parametrize("n", [5, 6])
def test_percentiles_of_another_type_equal_numpy(dtype, n):
    idx, x = _other(dtype, n)
    assert _bits(R.draw_percentiles(x, idx, 3)) == _bits(_numpy(x))


@pytest.mark.parametrize("dtype", OTHER_TYPES)
@pytest.mark.parametrize("n", [1, 5, 6])
def test_median_of_another_type_equals_numpy(dtype, n):
    """On `main` an odd count of float32, int32 or uint8 raised (an int64 view of the bytes)."""
    x = np.full(n, 5, dtype=dtype)
    got = R.sample_median(x)
    assert isinstance(got, float)
    assert _bits([got]) == _bits([float(np.median(x))])


def test_two_dimensional_samples_go_to_numpy():
    idx = np.array([0, 1, 1, 2, 0, 2])
    x = np.array([1.0, 2.0, 3.0])[idx].reshape(2, 3)
    assert _bits(R.draw_percentiles(x, idx, 3)) == _bits(_numpy(x))
    same = np.full((2, 3), 4.0)
    assert _bits([R.sample_median(same)]) == _bits([float(np.median(same))])


def test_a_list_goes_to_numpy():
    x = [1.0, 2.0, 2.0, 3.0]
    assert _bits(R.draw_percentiles(x, np.array([0, 1, 1, 2]), 3)) == _bits(_numpy(x))
    assert R.sample_median([4.0, 4.0, 4.0]) == 4.0


def test_float64_lines_still_take_the_fast_path(monkeypatch):
    """The guard leaves every caller's input (one-dimensional float64) on the fast path."""

    def fail(*a, **k):
        raise AssertionError("numpy was called")

    idx, x = _other(np.float64, 9)
    monkeypatch.setattr(R.np, "percentile", fail)
    monkeypatch.setattr(R.np, "median", fail)
    R.draw_percentiles(x, idx, 3)
    R.sample_median(np.full(9, 5.0))
