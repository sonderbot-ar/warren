"""Backlog #125: pooled misses scaled to each company, and the rule that compares it with M9."""

from datetime import date

import numpy as np
import pytest

from domains.evaluation import ranges as R
from domains.evaluation import scaled_ranges as S

ON = date(2021, 1, 1)


def pair(ticker, n, rev, ebit, h=1, filed=date(2020, 6, 1), period=None):
    return R.ErrorPair(f"{ticker}_{n}", ticker, h, period or f"P{n}", filed, rev, ebit)


def book(ticker, misses, **kw):
    """One pair per quarter, each miss used for both items unless a tuple."""
    out = []
    for n, m in enumerate(misses):
        rev, ebit = m if isinstance(m, tuple) else (m, m)
        out.append(pair(ticker, n, rev, ebit, **kw))
    return out


def samples(rev=100.0, ebit=10.0, n=1000):
    return {1: (np.full(n, rev), np.full(n, ebit))}


# -- the scale ---------------------------------------------------------------------------------


def test_the_scale_is_the_median_absolute_miss():
    own = book(
        "AAA", [0.01, -0.02, 0.03, -0.04, 0.05, -0.06, 0.07, -0.08, 0.09, -0.10, 0.11, -0.12]
    )
    s = S.company_scale(own, "revenue")
    assert s.value == pytest.approx(0.065) and s.raw == pytest.approx(0.065)
    assert (s.n_pairs, s.n_quarters, s.floored) == (12, 12, False)


def test_the_floor_sets_a_tiny_scale():
    own = book("AAA", [(0.001, 0.001)] * 12)
    assert S.company_scale(own, "revenue").value == S.FLOOR["revenue"]
    ebit = S.company_scale(own, "ebit")
    assert ebit.value == S.FLOOR["ebit"] and ebit.floored


def test_no_scale_below_twelve_pairs_or_eight_quarters():
    assert S.company_scale(book("AAA", [0.05] * 11), "revenue") is None
    # twelve pairs on four quarters (three origins each): too few quarters
    same = [pair("AAA", n, 0.05, 0.05, period=f"P{n // 3}") for n in range(12)]
    assert S.company_scale(same, "revenue") is None
    eight = [pair("AAA", n, 0.05, 0.05, period=f"P{n % 8}") for n in range(12)]
    assert S.company_scale(eight, "revenue").n_quarters == 8


# -- the scaled range --------------------------------------------------------------------------


def test_equal_scales_give_m9s_pooled_range_to_the_bit():
    """Every company with the same median absolute miss: rescaling is the identity, so the scaled
    range is M9's pooled range under the same seed."""
    rng = np.random.default_rng(7)
    rev_sizes, ebit_sizes = rng.uniform(0.001, 0.3, 12), rng.uniform(0.001, 0.1, 12)
    pairs = []
    for t in ("AAA", "BBB", "CCC"):  # the same sizes, shuffled, with their own signs
        rev = rng.permutation(rev_sizes) * rng.choice([-1.0, 1.0], 12)
        ebit = rng.permutation(ebit_sizes) * rng.choice([-1.0, 1.0], 12)
        pairs += book(t, [(float(a), float(b)) for a, b in zip(rev, ebit, strict=True)])
    for item in S.ITEMS:
        assert len({sc[item].value for sc in S.scales(pairs).values()}) == 1
    pooled = R.ranges(samples(), pairs, ON, "pooled", "AAA", 42, 1000)
    scaled = S.scaled_ranges(samples(), pairs, ON, "AAA", 42, 1000)
    assert scaled[1].range.revenue == pooled[1].revenue
    assert scaled[1].range.ebit == pooled[1].ebit


def test_a_volatile_company_widens_a_steady_ones_range_less_than_pooled():
    steady = book("AAA", [0.01 if i % 2 else -0.01 for i in range(12)])
    wild = book("BBB", [0.40 if i % 2 else -0.40 for i in range(12)])
    pairs = steady + wild
    pooled = R.ranges(samples(n=2000), pairs, ON, "pooled", "AAA", 1, 2000)[1].revenue
    scaled = S.scaled_ranges(samples(n=2000), pairs, ON, "AAA", 1, 2000)[1].range.revenue
    assert scaled[2] - scaled[0] < (pooled[2] - pooled[0]) / 10
    # and the volatile company gets its own size, not the steady one's
    wide = S.scaled_ranges(samples(n=2000), pairs, ON, "BBB", 1, 2000)[1].range.revenue
    assert wide[2] / wide[0] == pytest.approx(np.exp(0.8), rel=1e-9)


def test_a_pair_filed_the_next_day_is_used_neither_for_the_scale_nor_the_pool():
    pairs = book("AAA", [0.05] * 12) + book("BBB", [0.05] * 12)
    late = [pair("AAA", 99, 5.0, 5.0, filed=date(2021, 1, 2), period="LATE")]
    a = S.scaled_ranges(samples(n=500), pairs, ON, "AAA", 3, 500)[1]
    b = S.scaled_ranges(samples(n=500), pairs + late, ON, "AAA", 3, 500)[1]
    assert a.range == b.range and a.target == b.target


def test_a_company_without_a_scale_is_left_out_and_counted():
    pairs = book("AAA", [0.05] * 12) + book("BBB", [0.05] * 12) + book("CCC", [0.9] * 5)
    sr = S.scaled_ranges(samples(n=500), pairs, ON, "AAA", 3, 500)[1]
    assert sr.left_out == 5 and sr.range.n_errors == 24


def test_no_range_without_the_targets_own_scale_or_twenty_pairs():
    pairs = book("AAA", [0.05] * 5) + book("BBB", [0.05] * 30)
    assert S.scaled_ranges(samples(n=500), pairs, ON, "AAA", 3, 500)[1].range.revenue is None
    few = book("AAA", [0.05] * 12) + book("BBB", [0.05] * 5)
    sr = S.scaled_ranges(samples(n=500), few, ON, "AAA", 3, 500)[1]
    assert sr.range.revenue is None and sr.range.n_errors == 12


def test_the_same_seed_gives_the_same_range():
    rng = np.random.default_rng(1)
    pairs = book("AAA", list(rng.normal(0, 0.05, 12))) + book("BBB", list(rng.normal(0, 0.2, 12)))
    pairs = [R.ErrorPair(p.origin_id, p.ticker, 1, p.period, p.filed_at, float(p.revenue),
                         float(p.ebit)) for p in pairs]  # fmt: skip
    a = S.scaled_ranges(samples(n=800), pairs, ON, "AAA", 9, 800)[1].range
    b = S.scaled_ranges(samples(n=800), pairs, ON, "AAA", 9, 800)[1].range
    c = S.scaled_ranges(samples(n=800), pairs, ON, "AAA", 10, 800)[1].range
    assert a == b and a != c


# -- the comparison ----------------------------------------------------------------------------


def row(sid, ticker, actual, p10, p90, item="revenue", h=1, end="2022-03-31", status="ok"):
    return {"subject_id": sid, "origin_ticker": ticker, "item": item, "horizon": h,
            "period_end": end, "actual": actual, "actual_revenue": 100.0, "p10": p10,
            "p90": p90, "status": status}  # fmt: skip


def test_common_keeps_only_quarters_both_have():
    pooled = [row("A_1", "A", 1, 0, 2), row("A_2", "A", 1, 0, 2)]
    scaled = [row("A_1", "A", 1, 0, 2), row("A_2", "A", None, None, None, status="no_history")]
    p, s = S.common(pooled, scaled)
    assert [r["subject_id"] for r in p] == [r["subject_id"] for r in s] == ["A_1"]


def test_verdict_order_ranks_every_fail_and_no_data_last():
    ranks = [S.verdict_rank(v) for v in ("met for every company", "met on average",
                                          "inconclusive", "failed: too wide",
                                          "failed: too narrow", "no data")]  # fmt: skip
    assert ranks == [0, 1, 2, 3, 3, 3]


def result(item, vp, vs, bp, bs, mp, ms):
    return S.ItemResult(item, 10, {"pooled": vp, "scaled": vs}, {"pooled": bp, "scaled": bs},
                        {"pooled": mp, "scaled": ms})  # fmt: skip


def test_better_needs_every_part_on_each_item():
    ok = result("revenue", "failed: too wide", "met on average", 3, 5, 0.6, 0.5)
    same = result("ebit", "met on average", "met on average", 4, 4, 0.3, 0.2)
    assert S.better([ok, same])
    # wins coverage and band count but loses the interval score: not better
    worse_score = result("ebit", "met on average", "met on average", 4, 6, 0.3, 0.31)
    assert not S.better([ok, worse_score])
    # a worse verdict on one item: not better
    worse_verdict = result("ebit", "met on average", "inconclusive", 4, 6, 0.3, 0.2)
    assert not S.better([ok, worse_verdict])
    # fewer companies in band on one item: not better
    fewer = result("ebit", "met on average", "met on average", 4, 3, 0.3, 0.2)
    assert not S.better([ok, fewer])
    # no strict gain in band count on either item: not better
    flat = result("revenue", "failed: too wide", "met on average", 3, 3, 0.6, 0.5)
    assert not S.better([flat, same])


def test_item_result_scores_both_on_common_quarters():
    pooled = [row("A_1", "A", 1.0, 0.0, 2.0), row("A_2", "A", 5.0, 0.0, 2.0),
              row("A_3", "A", 1.0, 0.0, 2.0)]  # fmt: skip
    scaled = [row("A_1", "A", 1.0, 0.5, 1.5), row("A_2", "A", 5.0, 4.0, 6.0),
              row("A_3", "A", None, None, None, status="no_history")]  # fmt: skip
    x = S.item_result("revenue", pooled, scaled)
    assert x.quarters == 2
    # pooled: widths 2 and 2, the second missed by 3 → (2 + 2 + 10·3) / 100 / 2
    assert x.mean_score["pooled"] == pytest.approx((2 + 2 + 30) / 100 / 2)
    assert x.mean_score["scaled"] == pytest.approx((1 + 2) / 100 / 2)
