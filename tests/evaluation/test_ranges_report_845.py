"""Backlog #845: a record with a miss never reads surer than one with none, and the cautious
block count (`ranges_report.edge_read`, `perfect_bound`, `blocks_bound`)."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from domains.evaluation import ranges_report as RR
from tests.evaluation.test_run_ranges import row


def thick(k, per=10, off=(), inside=True):
    """k calendar quarters with `per` rows each; the quarters in `off` have one row the other
    way."""
    out = []
    for i in range(k):
        y, q = 2018 + i // 4, i % 4 + 1
        for j in range(per):
            way = inside if not (i in off and j == 0) else not inside
            r = row("AAA", f"FY{y}Q{q}", f"{y}-{q * 3:02d}-28", inside=way, sid=f"o{i}_{j}")
            out.append(r | {"horizon": j % 4 + 1})
    return out


def read(rows):
    return RR.edge_read(rows, RR.cluster_bootstrap(rows))


@pytest.mark.parametrize("k", [1, 12, 14, 30])
def test_the_perfect_bound_is_the_all_or_none_bound(k):
    assert RR.perfect_bound(k, "inside") == RR.all_or_none_bound(k, True)
    assert RR.perfect_bound(k, "outside") == RR.all_or_none_bound(k, False)


def test_the_block_count():
    # 24 quarters are 6 blocks of four: 0.05^(1/6) = 0.6070; 60 are 15: 0.8190
    assert RR.blocks_bound(24, "inside")[0] == pytest.approx(0.6070, abs=1e-4)
    assert RR.blocks_bound(60, "inside")[0] == pytest.approx(0.8190, abs=1e-4)
    assert RR.blocks_bound(5, "outside") == RR.perfect_bound(2, "outside")


def test_every_row_inside_is_read_by_the_perfect_bound():
    e = read(thick(14))
    assert (e.reason, e.side, e.k) == ("all_or_none", "inside", 14)
    assert e.read == e.perfect == RR.all_or_none_bound(14, True)


def test_one_quarter_off_reads_no_surer_than_none():
    rows = thick(24, off={5})
    boot = RR.cluster_bootstrap(rows)
    perfect = RR.perfect_bound(24, "inside")
    assert boot[0] > perfect[0]  # the S1 case: the bootstrap alone reads surer than perfect
    e = RR.edge_read(rows, boot)
    assert e.reason == "surer_than_perfect"
    assert e.read == (perfect[0], boot[1])


def test_a_bootstrap_already_below_the_perfect_low_stands():
    rows = thick(14, per=1, off={3})  # one row per quarter: the miss weighs a whole quarter
    boot = RR.cluster_bootstrap(rows)
    assert boot[0] < RR.perfect_bound(14, "inside")[0]
    assert RR.edge_read(rows, boot) is None


def test_the_outside_side_mirrors():
    rows = thick(24, off={5}, inside=False)
    boot = RR.cluster_bootstrap(rows)
    e = RR.edge_read(rows, boot)
    perfect = RR.perfect_bound(24, "outside")
    assert (e.reason, e.side) == ("surer_than_perfect", "outside")
    assert e.read == (boot[0], perfect[1])
    assert read(thick(14, inside=False)).read == RR.all_or_none_bound(14, False)


def test_k_counts_only_scored_quarters():
    rows = thick(14) + [row("AAA", "FY2030Q1", "2030-03-28") | {"status": "no_history"}]
    assert read(rows).k == 14


def test_no_read_without_an_interval_or_rows():
    assert RR.edge_read(thick(14), None) is None
    assert RR.edge_read([], (0.5, 0.9)) is None


@settings(max_examples=40, deadline=None)
@given(st.integers(12, 40), st.sets(st.integers(0, 39), max_size=6), st.integers(1, 12))
def test_the_read_low_end_never_tops_the_perfect_record(k, off, per):
    rows = thick(k, per=per, off={i for i in off if i < k})
    boot = RR.cluster_bootstrap(rows)
    e = RR.edge_read(rows, boot)
    low = e.read[0] if e else boot[0]
    assert low <= RR.perfect_bound(k, "inside")[0] + 1e-12
    assert RR.blocks_bound(k, "inside")[0] <= RR.perfect_bound(k, "inside")[0]


@settings(max_examples=30, deadline=None)
@given(st.integers(12, 30), st.sets(st.integers(0, 29), max_size=5), st.integers(2, 10))
def test_one_more_quarter_off_never_raises_the_read_low_end(k, off, per):
    """The analyst's S1, stated directly: flipping one more row from inside to outside, with the
    same quarters and seed, never reads surer."""
    off = {i for i in off if i < k}
    extra = next(i for i in range(k) if i not in off) if len(off) < k else None
    if extra is None:
        return

    def low(o):
        rows = thick(k, per=per, off=o)
        boot = RR.cluster_bootstrap(rows)
        e = RR.edge_read(rows, boot)
        return e.read[0] if e else boot[0]

    assert low(off | {extra}) <= low(off) + 1e-12
