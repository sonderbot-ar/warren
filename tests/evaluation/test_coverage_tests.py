"""Backlog #862 item 3: the miss-rate and runs tests for the ranges (report only)."""

import itertools
import math
from pathlib import Path

import numpy as np
import pytest

from domains.evaluation import coverage_tests as C
from domains.evaluation import ranges_report as RR
from domains.evaluation import run_ranges


def pmf(k, n, p=0.2):
    return math.comb(n, k) * p**k * (1 - p) ** (n - k)


# -- the miss rate ----------------------------------------------------------------------------


def test_the_exact_binomial_p_matches_hand_values():
    # x = 2 of 10 is the most likely count: every count is no more likely, p = 1
    assert C.binom_two_sided(2, 10) == pytest.approx(1.0)
    # x = 0 of 20: P(9) = .0074 < P(0) = .0115 < P(8) = .0222, so p = P(0) + P(X ≥ 9)
    assert pmf(9, 20) < pmf(0, 20) < pmf(8, 20)
    want = pmf(0, 20) + sum(pmf(k, 20) for k in range(9, 21))
    assert C.binom_two_sided(0, 20) == pytest.approx(want, rel=1e-12)
    with pytest.raises(ValueError):
        C.binom_two_sided(3, 2)


def test_the_accepted_misses_at_23_and_24_quarters_are_2_to_8():
    assert C.accepted_misses(23) == (2, 8)
    assert C.accepted_misses(24) == (2, 8)
    assert C.binom_two_sided(9, 23) == pytest.approx(0.033, abs=5e-4)
    assert C.binom_two_sided(1, 23) == pytest.approx(0.067, abs=5e-4)


def test_at_23_and_24_quarters_the_exact_test_gives_the_65_to_95_verdict_at_every_count():
    for n in (23, 24):
        for x in range(n + 1):
            assert C.rate_verdict(x, n) == run_ranges.verdict((n - x) / n), (n, x)


def test_the_band_table_shows_where_the_rules_differ():
    lines = C.band_table([23, 10])
    assert "| 23 | 15–21 (65.2%–91.3%) | 15–21 | yes |" in lines
    # at 10 quarters the band accepts 7–9 inside, the exact test 6–10 (0 to 4 misses)
    assert C.accepted_misses(10) == (0, 4)
    assert any(line.startswith("| 10 |") and line.endswith("| no |") for line in lines)


def test_kupiec_lr_is_zero_at_the_target_and_matches_a_hand_case():
    assert C.kupiec_lr(4, 20) == pytest.approx(0.0, abs=1e-12)
    hand = -2 * (2 * math.log(0.2) + 18 * math.log(0.8) - 2 * math.log(0.1) - 18 * math.log(0.9))
    assert C.kupiec_lr(2, 20) == pytest.approx(hand)
    assert C.kupiec_lr(0, 20) == pytest.approx(-2 * 20 * math.log(0.8))
    assert C.chi2_sf_1(3.841458820694124) == pytest.approx(0.05, abs=1e-9)


def test_the_rate_verdict_says_which_way():
    assert C.rate_verdict(12, 23) == "too_narrow"
    assert C.rate_verdict(0, 23) == "too_wide"
    assert C.rate_verdict(5, 23) == "held"


# -- the rows ---------------------------------------------------------------------------------


def rr(ticker, as_of, period, period_end, horizon=1, pool="pooled", item="revenue",
       status="ok", actual=100.0, p10=90.0, p90=110.0):  # fmt: skip
    return {
        "subject_kind": "origin", "subject_id": f"{ticker}_{as_of}", "origin_ticker": ticker,
        "variant": "baseline", "as_of": as_of, "pool": pool, "item": item, "period": period,
        "period_end": period_end, "horizon": horizon, "status": status, "actual": actual,
        "p10": p10, "p90": p90,
    }  # fmt: skip


def test_dedup_runs_before_the_2021_cut():
    rows = [
        # FY2021Q1 first forecast in December 2020: dropped, not kept from the January origin
        rr("A", "2020-12-01", "FY2021Q1", "2021-03-31", actual=200.0),
        rr("A", "2021-01-01", "FY2021Q1", "2021-03-31"),
        # FY2021Q2 first forecast in April 2021, again in May (same quarter): the April row
        rr("A", "2021-04-01", "FY2021Q2", "2021-06-30"),
        rr("A", "2021-05-01", "FY2021Q2", "2021-06-30", actual=200.0),
        rr("A", "2021-07-01", "FY2021Q3", "2021-09-30", status="missing"),
        {**rr("A", "2021-07-01", "FY2021Q3", "2021-09-30"), "variant": "llm_named"},
    ]
    out = C.rows_for_test(rows)
    assert [(r["period"], r["as_of"], r["ticker"]) for r in out] == [
        ("FY2021Q2", "2021-04-01", "A")
    ]


def test_the_dedup_matches_the_track_records_then_cuts():
    from domains.evaluation import track_record

    rows = [
        rr("A", d, p, "2021-01-01", status=s)
        for d, p, s in (("2020-12-01", "FY2021Q1", "ok"), ("2021-01-01", "FY2021Q1", "ok"),
                        ("2021-02-01", "FY2021Q2", "ok"), ("2021-03-01", "FY2021Q2", "ok"),
                        ("2021-04-01", "FY2021Q3", "ok"))
    ]  # fmt: skip
    theirs = track_record.dedup_scored([{**r, "ticker": "A"} for r in rows])
    want = [r for r in theirs if r["as_of"] >= "2021-01-01"]
    got = C.rows_for_test(rows)
    assert [(r["period"], r["as_of"]) for r in got] == [(r["period"], r["as_of"]) for r in want]


def test_sequences_order_by_fiscal_quarter_and_pairs_skip_a_gap():
    rows = [
        {**rr("A", "2021-01-01", p, "2021-01-01"), "ticker": "A"}
        for p in ("FY2022Q1", "FY2021Q3", "FY2021Q4", "FY2022Q3")
    ]
    seq = C.sequences(rows)[("pooled", "A", "revenue")]
    assert [h.period for h in seq] == ["FY2021Q3", "FY2021Q4", "FY2022Q1", "FY2022Q3"]
    assert C.pair_index(seq) == [(0, 1), (1, 2)]


def hits(pattern: str, start_fy=2021):
    """'0' inside, 'b' below p10, 'a' above p90, '.' a missing quarter."""
    out = []
    fy, q = start_fy, 1
    for ch in pattern:
        if ch != ".":
            out.append(C.Hit(f"FY{fy}Q{q}", f"{fy}-01-01", ch != "0", ch == "b", ch == "a"))
        fy, q = (fy + 1, 1) if q == 4 else (fy, q + 1)
    return out


# -- independence -----------------------------------------------------------------------------


def test_transitions_and_lr_ind_match_a_hand_case():
    h = hits("0011000100")
    miss = [x.miss for x in h]
    t = C.transitions(miss, C.pair_index(h))
    assert (t.n00, t.n01, t.n10, t.n11) == (4, 2, 2, 1)
    p0, p1, p = 2 / 6, 1 / 3, 3 / 9

    def ll(k, m, q):
        return k * math.log(q) + (m - k) * math.log(1 - q)

    hand = -2 * (ll(3, 9, p) - ll(2, 6, p0) - ll(1, 3, p1))
    assert C.lr_ind(miss, C.pair_index(h)) == pytest.approx(hand, abs=1e-12)
    assert hand == pytest.approx(0.0, abs=1e-12)  # π0 = π1: no evidence either way


def test_lr_ind_is_finite_when_the_only_miss_is_the_last_quarter():
    h = hits("0000000001")
    t = C.transitions([x.miss for x in h], C.pair_index(h))
    assert (t.n10 + t.n11, t.pi1) == (0, None)
    assert math.isfinite(C.lr_ind([x.miss for x in h], C.pair_index(h)))


def test_a_run_of_misses_is_in_runs_and_its_quarters_are_named():
    h = hits("00000000aaaaa0000000")
    c = C.cell("pooled", "A", "revenue", h, draws=2000)
    assert c.runs == "in_runs" and c.ind_p < 0.01
    assert c.run_quarters == [["FY2023Q1", "FY2023Q2", "FY2023Q3", "FY2023Q4", "FY2024Q1"]]
    assert (c.below, c.above, c.misses) == (0, 5, 5)


def test_an_alternating_sequence_rarely_repeats():
    c = C.cell("pooled", "A", "revenue", hits("0b0b0b0b0b0b0b0b0b0b"), draws=2000)
    assert c.runs == "rarely_repeat" and c.run_quarters == []


def test_one_miss_or_none_cannot_tell():
    assert C.cell("pooled", "A", "ebit", hits("0" * 22 + "a"), draws=200).runs == "cannot_tell"
    c = C.cell("pooled", "A", "ebit", hits("0" * 23), draws=200)
    assert (c.runs, c.smallest_p, c.rate) == ("cannot_tell", 1.0, "too_wide")


def test_two_misses_on_23_quarters_a_middle_pair_gives_22_of_253_an_end_pair_2_of_253():
    pairs = C.pair_index(hits("0" * 23))
    # the largest LR_ind: both misses at the very end (π1 = 1) or start; 2 of C(23, 2) = 253
    assert C.smallest_p(23, 2, pairs) == pytest.approx(2 / 253)
    # misses and insides swapped give the same distribution
    assert C.smallest_p(23, 21, pairs) == pytest.approx(2 / 253)
    # an adjacent pair in the middle: 22 of the 253 arrangements are at least as extreme
    mid = [False] * 23
    mid[10] = mid[11] = True
    every = np.zeros((253, 23), dtype=np.int8)
    for row, (i, j) in enumerate(itertools.combinations(range(23), 2)):
        every[row, [i, j]] = 1
    lrs = C.lr_ind_many(every, pairs)
    assert np.mean(lrs >= C.lr_ind(mid, pairs) - 1e-9) == pytest.approx(22 / 253)
    assert C.smallest_p(60, 30, C.pair_index(hits("0" * 60))) is None


def test_the_smallest_p_counts_ties_across_chunks(monkeypatch):
    h = hits("0" * 12)
    whole = C.smallest_p(12, 3, C.pair_index(h))
    monkeypatch.setattr(C, "CHUNK", 7)
    assert C.smallest_p(12, 3, C.pair_index(h)) == pytest.approx(whole)


def test_the_permutation_keeps_the_misses_and_the_gaps():
    h = hits("0a.0a0..0aa0")
    miss = [x.miss for x in h]
    rng = np.random.Generator(np.random.PCG64(1))
    shuffled = rng.permuted(np.tile(np.array(miss, dtype=np.int8), (50, 1)), axis=1)
    assert (shuffled.sum(axis=1) == sum(miss)).all() and shuffled.shape[1] == len(h)
    assert C.pair_index(h) == [(0, 1), (2, 3), (3, 4), (5, 6), (6, 7), (7, 8)]


def test_a_cells_p_is_reproducible_and_does_not_depend_on_other_cells():
    a = hits("00a0aa000b00a00000aa000")
    first = C.cell("pooled", "A", "revenue", a, draws=500).ind_p
    C.cell("pooled", "B", "revenue", hits("0a" * 11), draws=500)
    assert C.cell("pooled", "A", "revenue", a, draws=500).ind_p == first
    assert C.cell("own", "A", "revenue", a, draws=500).ind_p != pytest.approx(first, abs=0)


def test_runs_verdict_branches():
    t_up, t_down = C.Transitions(10, 2, 2, 3), C.Transitions(5, 5, 5, 0)
    assert C.runs_verdict(0.01, 0.001, t_up) == "in_runs"
    assert C.runs_verdict(0.01, 0.001, t_down) == "rarely_repeat"
    assert C.runs_verdict(0.5, 0.001, t_up) == "no_runs"
    assert C.runs_verdict(0.01, 0.2, t_up) == "cannot_tell"
    assert C.runs_verdict(0.01, None, t_up) == "in_runs"


# -- the whole test ---------------------------------------------------------------------------


def build_rows():
    rows = []
    for t, pattern in (("A", "0000aaaa000000000000"), ("B", "0a00000a0000b0000000")):
        for i, ch in enumerate(pattern):
            fy, q = 2021 + i // 4, i % 4 + 1
            as_of = f"{2021 + i // 4}-{3 * (q - 1) + 1:02d}-01"
            actual = {"0": 100.0, "a": 120.0, "b": 80.0}[ch]
            for pool in C.POOLS:
                rows.append(rr(t, as_of, f"FY{fy}Q{q}", f"{fy}-06-30", pool=pool, actual=actual))
                rows.append(rr(t, as_of, f"FY{fy}Q{q}", f"{fy}-06-30", pool=pool, horizon=2))
    return rows


def test_run_tests_reads_a_build_and_renders(monkeypatch):
    monkeypatch.setattr(RR, "load_results", lambda conn, build_id: build_rows())
    res = C.run_tests(None, "b1", draws=300)  # type: ignore[arg-type]
    assert len(res.cells) == 2 * len(C.POOLS) and len(res.judged()) == 2
    a = next(c for c in res.judged() if c.ticker == "A")
    assert (a.n, a.misses, a.runs, a.rate, a.app) == (20, 4, "in_runs", "held", "held")
    # the headline pools horizons 1 and 2: A has 36 of 40 inside, 90%
    assert res.headline[("pooled", "A", "revenue")] == "held"
    assert res.n_in_runs == 1 and not res.gate_met
    text = C.render(res)
    assert "**Not met.**" in text and "## Pool `pooled` (judged)" in text
    assert "- A revenue: FY2022Q1 to FY2022Q4" in text
    assert "| pooled | revenue | 40 | 82.5% |" in text  # 4 + 3 misses of 40
    assert "## Where the exact miss-rate test" in text


def test_the_command_takes_its_flags():
    from domains.evaluation import __main__ as cli

    args = cli.build_parser().parse_args(["ranges", "coverage-tests", "--build", "b", "--out", "x"])
    assert (args.build, args.out, args.func) == ("b", Path("x"), cli.cmd_ranges_coverage_tests)
