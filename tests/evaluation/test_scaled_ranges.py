"""Backlog #125: pooled misses scaled to each company, and the rule that compares it with M9."""

from datetime import date, timedelta

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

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


# -- where a company's scaled range misses (#785 item 1) ----------------------------------------


def zrow(ticker, period, z, item="revenue", scale=0.1, h=1, end="2023-03-31", sid=None):
    """A scored row whose own miss is z typical misses (scale after its floor)."""
    sc = S.Scale(scale, scale, 12, 8)
    if item == "revenue":
        forecast, actual = 100.0, 100.0 * float(np.exp(z * scale))
    else:
        forecast, actual = 10.0, 10.0 + z * scale * 100.0
    return {"subject_id": sid or f"{ticker}_{period}_{h}", "origin_ticker": ticker,
            "item": item, "horizon": h, "period": period, "period_end": end,
            "forecast": forecast, "actual": actual, "actual_revenue": 100.0, "p10": -1e9,
            "p90": 1e9, "status": "ok", "scale": sc}  # fmt: skip


def test_z_is_the_rows_own_miss_over_its_floored_scale():
    assert S.standardised(zrow("A", "FY2023Q1", 2.5)) == pytest.approx(2.5)
    assert S.standardised(zrow("A", "FY2023Q1", -1.5, item="ebit", scale=0.02)) == pytest.approx(
        -1.5
    )
    floored = zrow("A", "FY2023Q1", 1.0, scale=0.01)
    floored["scale"] = S.Scale(0.01, 0.002, 12, 8)  # the range used the floor, so z does too
    assert S.standardised(floored) == pytest.approx(1.0)
    assert S.standardised({**zrow("A", "FY2023Q1", 1.0), "scale": None}) is None
    assert S.standardised({**zrow("A", "FY2023Q1", 1.0), "status": "missing"}) is None


def test_bias_and_spread_are_read_apart():
    rows = [zrow("A", f"FY2023Q{q}", 2.0, h=h) for q in range(1, 5) for h in (1, 2)]
    p = S.profile(rows)
    assert p.bias == pytest.approx(2.0) and p.spread == pytest.approx(0.0, abs=1e-12)
    assert p.one_sided and not p.too_small
    wide = [zrow("A", f"FY2023Q{q}", z) for q, z in zip(range(1, 5), (-3, -2, 2, 3), strict=True)]
    w = S.profile(wide)
    assert w.bias == pytest.approx(0.0) and w.spread == pytest.approx(2.5)
    assert w.too_small and not w.one_sided


def test_the_one_sided_share_counts_quarters_not_rows():
    rows = [zrow("A", "FY2023Q1", 3.0, sid=f"o{i}") for i in range(10)]
    rows += [zrow("A", "FY2023Q2", -0.5), zrow("A", "FY2023Q3", -0.5)]
    p = S.profile(rows)
    assert (p.rows, p.quarters) == (12, 3)
    assert p.positive_quarters == pytest.approx(1 / 3)
    assert not p.one_sided  # ten rows up, but one quarter of three


def test_the_cut_offs_and_too_few_quarters():
    two = [zrow("A", "FY2023Q1", 4.0), zrow("A", "FY2023Q2", -4.0)]
    assert not S.profile(two).one_sided and not S.profile(two).too_small
    just = [zrow("A", f"FY2023Q{q}", 0.99) for q in range(1, 4)]  # |bias| must exceed 1
    assert not S.profile(just).one_sided
    more = [zrow("A", f"FY2023Q{q}", 1.01) for q in range(1, 4)]
    assert S.profile(more).one_sided


def test_below_and_above_and_rows_without_a_scale_are_skipped():
    rows = [zrow("A", f"FY2023Q{q}", 1.0) for q in range(1, 4)]
    rows[0] = {**rows[0], "p10": 200.0, "p90": 300.0}  # actual below
    rows[1] = {**rows[1], "p10": 0.0, "p90": 50.0}  # actual above
    rows.append({**zrow("A", "FY2023Q4", 9.0), "scale": None})
    rows.append({**zrow("A", "FY2024Q1", 9.0), "status": "no_history"})
    p = S.profile(rows)
    assert (p.rows, p.inside, p.below, p.above) == (3, 1, 1, 1)
    assert S.profile([rows[-1]]) is None


def test_profiles_by_year_and_the_reading():
    rows = [zrow("A", f"FY2021Q{q}", 3.0, end=f"2021-0{q * 2}-30") for q in range(1, 5)]
    rows += [zrow("A", f"FY2022Q{q}", 0.1 * q, end=f"2022-0{q * 2}-30") for q in range(1, 5)]
    for r in rows[:3]:
        r["p90"] = 50.0  # three 2021 rows above the range
    by_year = S.profiles(rows, S._year)
    assert list(by_year) == ["2021", "2022"]
    assert by_year["2021"].one_sided and not by_year["2022"].one_sided
    assert S.reading(by_year) == "2021 (one-sided, above): 3 of its 3 rows outside the range"
    assert S.reading({"2022": by_year["2022"]}) == "no year is one-sided or outgrew its scale"
    inside = S.profiles([{**r, "p90": 1e9} for r in rows], S._year)
    assert S.reading(inside) == "2021 (one-sided, above), but no row is outside the range"


def test_horizon_and_quarter_tables_only_for_a_too_narrow_company():
    narrow = [{**zrow("A", f"FY2023Q{q}", 3.0, h=h), "p90": 50.0}
              for q in range(1, 5) for h in (1, 2)]  # fmt: skip
    fine = [zrow("B", f"FY2023Q{q}", 0.5) for q in range(1, 5)]
    text = "\n".join(S.miss_section(narrow + fine))
    assert "### revenue, A: by horizon and fiscal quarter" in text
    assert "### revenue, B: by horizon" not in text
    assert "| h2 | 4 | 4 |" in text and "| Q3 | 2 | 1 |" in text


# -- the scaled range without changes of basis (#785 item 4) -------------------------------------


def test_a_flagged_pair_leaves_for_both_items_and_order_is_kept():
    pairs = book("AAA", [0.05] * 4)
    kept = S.without(pairs, {("AAA_1", "P1")})
    assert [p.origin_id for p in kept] == ["AAA_0", "AAA_2", "AAA_3"]
    assert S.without(pairs, ()) == pairs
    assert S.without(pairs, {("AAA_1", "P2")}) == pairs  # the period must match too


def test_dropping_flagged_pairs_changes_the_scale_and_can_remove_it():
    flagged = book("AAA", [0.05] * 12) + [pair("AAA", 50 + i, 0.9, 0.9) for i in range(12)]
    drop = {(p.origin_id, p.period) for p in flagged if p.revenue == 0.9}
    others = book("BBB", [0.05] * 12)
    before = S.scales(flagged + others)["AAA"]["revenue"].value
    after = S.scales(S.without(flagged + others, drop))["AAA"]["revenue"].value
    assert before == pytest.approx(0.475) and after == pytest.approx(0.05)
    few = book("CCC", [0.05] * 12)
    gone = S.without(few, {(p.origin_id, p.period) for p in few[:1]})
    assert S.scales(gone)["CCC"]["revenue"] is None  # 11 pairs: below the minimum


def test_no_flags_give_the_scaled_rows_to_the_bit():
    rng = np.random.default_rng(5)
    pairs = book("AAA", list(rng.normal(0, 0.05, 12))) + book("BBB", list(rng.normal(0, 0.2, 12)))
    pairs = [R.ErrorPair(p.origin_id, p.ticker, 1, p.period, p.filed_at, float(p.revenue),
                         float(p.ebit)) for p in pairs]  # fmt: skip
    a = S.scaled_ranges(samples(n=800), pairs, ON, "AAA", 9, 800)[1]
    b = S.scaled_ranges(samples(n=800), S.without(pairs, set()), ON, "AAA", 9, 800)[1]
    assert a.range == b.range and a.target == b.target


def brow(sid, ticker, period, inside, item="revenue", tail=None):
    r = row(sid, ticker, 1.0, 0.0 if inside else 5.0, 2.0 if inside else 6.0, item=item)
    return {**r, "period": period, "tail": tail or {}}


def test_the_basis_section_gives_coverage_with_and_without_flagged_scored_rows():
    scaled, without_ = [], []
    for item in S.ITEMS:
        for i in range(4):
            tail = {"A": [10, 3]} if item == "revenue" else {}
            scaled.append(brow(f"A_{i}", "A", f"P{i}", True, item, tail))
            without_.append(brow(f"A_{i}", "A", f"P{i}", i != 0, item, {"A": [8, 1]}))
    drop = {("A_0", "P0"): "A", ("A_x", "P9"): "A"}
    text = "\n".join(S.basis_section(scaled, without_, drop))
    assert "| A | 4 | 100.0% | 75.0% | 1 | 100.0% | 100.0% |" in text
    assert "- A: 2 pairs; P0, P9" in text
    assert "- A: 30.0% → 12.5%" in text


# -- the year-end and filing-day check of the flags (#789) -------------------------------------

F = date(2021, 6, 30)


def flag_db(rows):
    """An in-memory store with origins and their stored misses: (origin, as_of, period, item,
    actual_filed_at or None)."""
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE forecast_origins (origin_id TEXT, ticker TEXT, as_of TEXT)")
    conn.execute(
        "CREATE TABLE baseline_errors (origin_id TEXT, period TEXT, item TEXT, "
        "actual_filed_at TEXT)"
    )
    for o, as_of, period, item, filed in rows:
        seen = conn.execute("SELECT 1 FROM forecast_origins WHERE origin_id = ?", (o,)).fetchone()
        if seen is None:
            conn.execute("INSERT INTO forecast_origins VALUES (?, 'AAA', ?)", (o, as_of))
        conn.execute("INSERT INTO baseline_errors VALUES (?, ?, ?, ?)", (o, period, item, filed))
    return conn


def fake_flags(monkeypatch, flags):
    """`basis_flag_dates` from a list of (origin, period, item, origin as_of, appears, gone,
    own date): a flag is read on `on` when its origin is before `on`, appears <= on, and gone is
    None or after `on`."""
    from domains.evaluation import run_ranges

    def read(conn, ticker, on):
        return {
            (o, p, i): own
            for o, p, i, as_of, appears, gone, own in flags
            if as_of < on and appears <= on and (gone is None or gone > on)
        }

    monkeypatch.setattr(run_ranges, "basis_flag_dates", read)


O1 = ("AAA_2019-12-01", "FY2020Q1", "revenue")
FILED = date(2020, 4, 30)
FILED_TEXT = FILED.isoformat()


def one_flag(monkeypatch, appears=FILED, gone=None, own=FILED, stored=FILED_TEXT):
    fake_flags(monkeypatch, [(*O1, date(2019, 12, 1), appears, gone, own)])
    return flag_db([(O1[0], "2019-12-01", O1[1], O1[2], stored)])


def kinds(check):
    return [(d.kind, d.on) for d in check.differences]


def test_check_days_are_year_ends_and_each_filing_day_with_the_day_before():
    days = S.check_days(range(2019, 2022), {FILED}, F)
    assert days == [date(2019, 12, 31), date(2020, 4, 29), FILED, date(2020, 12, 31)]
    assert S.check_days([2021], set(), date(2021, 12, 31)) == []  # the final day is skipped
    assert S.check_days([2021], {FILED}, F) == []  # a filing day before the first year
    assert S.check_days([2019], {FILED}, F) == [date(2019, 12, 31)]  # or after the last
    assert S.check_days([], {FILED}, F) == []


def test_a_flag_read_on_its_own_filing_day_passes(monkeypatch):
    check = S.basis_flags_check(one_flag(monkeypatch), ["AAA"], F, range(2019, 2021))
    assert check.differences == [] and check.checks == 4 and check.flags == {"AAA": 1}
    assert S.render_check(check)[-1] == "4 checks, no difference"


def test_a_flag_that_appears_only_after_its_filing_is_later_only(monkeypatch):
    conn = one_flag(monkeypatch, appears=date(2020, 7, 1))  # in the same calendar year
    check = S.basis_flags_check(conn, ["AAA"], F, range(2019, 2021))
    assert kinds(check) == [("later_only", FILED)]  # the year end alone would not see it
    assert "1 difference: not point in time" in S.render_check(check)[-1]


def test_a_flag_read_before_its_actual_was_filed_is_look_ahead(monkeypatch):
    conn = one_flag(monkeypatch, appears=date(2020, 1, 1))
    check = S.basis_flags_check(conn, ["AAA"], F, range(2019, 2021))
    assert kinds(check) == [("look_ahead", date(2020, 4, 29))]
    assert check.differences[0].detail == f"filed {FILED}"


def test_a_flag_a_later_filing_took_away_is_taken_away(monkeypatch):
    # appears on its filing day and goes on the next filing day, both inside 2020
    gone = date(2020, 10, 1)
    fake_flags(monkeypatch, [(*O1, date(2019, 12, 1), FILED, gone, FILED)])
    conn = flag_db(
        [
            (O1[0], "2019-12-01", O1[1], O1[2], FILED.isoformat()),
            ("AAA_2020-06-01", "2020-06-01", "FY2020Q3", "revenue", gone.isoformat()),
        ]
    )
    check = S.basis_flags_check(conn, ["AAA"], F, range(2019, 2021))
    # gone from the final flags, so nothing is due; every filing day sees it come and go
    assert kinds(check) == [("taken_away", FILED), ("taken_away", date(2020, 9, 30))]
    assert check.flags == {"AAA": 0}


def test_an_undated_flag_fails_and_is_left_out_of_the_days(monkeypatch):
    check = S.basis_flags_check(one_flag(monkeypatch, stored=None), ["AAA"], F, [2020])
    assert kinds(check) == [("undated", F)]
    assert check.days == {"AAA": [date(2020, 12, 31)]}


def test_a_flag_whose_own_date_is_not_the_stored_one_is_a_date_mismatch(monkeypatch):
    conn = one_flag(monkeypatch, own=date(2020, 5, 2))
    check = S.basis_flags_check(conn, ["AAA"], F, [2020])
    assert kinds(check) == [("date_mismatch", F)]
    assert check.differences[0].detail == f"own 2020-05-02, stored {FILED}"


def test_an_origin_dated_on_the_day_is_not_due_that_day(monkeypatch):
    # the flag's actual is filed on the origin's own date: neither side has it that day
    fake_flags(monkeypatch, [(*O1, date(2019, 12, 31), date(2019, 12, 31), None,
                              date(2019, 12, 31))])  # fmt: skip
    conn = flag_db([(O1[0], "2019-12-31", O1[1], O1[2], "2019-12-31")])
    assert S.basis_flags_check(conn, ["AAA"], F, [2019, 2020]).differences == []


def test_an_ebit_flag_is_due_on_its_own_items_filing_day(monkeypatch):
    # revenue filed first, EBIT later: each flag is cut by its own item's stored date
    ebit = (O1[0], O1[1], "ebit")
    later = date(2020, 5, 15)
    fake_flags(monkeypatch, [(*O1, date(2019, 12, 1), FILED, None, FILED),
                             (*ebit, date(2019, 12, 1), FILED, None, later)])  # fmt: skip
    conn = flag_db([(O1[0], "2019-12-01", O1[1], "revenue", FILED.isoformat()),
                    (O1[0], "2019-12-01", O1[1], "ebit", later.isoformat())])  # fmt: skip
    check = S.basis_flags_check(conn, ["AAA"], F, [2020])
    # read with revenue's filing, the EBIT flag is ahead of its stored date
    assert ("look_ahead", FILED) in kinds(check)
    assert ("look_ahead", date(2020, 5, 14)) in kinds(check)


# -- follow-ups (#791): the quarter's date, a flag with no filing, the days rule as a property ---


def test_a_revenue_flag_read_before_its_quarters_ebit_is_a_partial_quarter_read(monkeypatch):
    # revenue filed on FILED, EBIT on `later`: both stored rows carry the quarter's date
    # (`actuals.first_reported`), and the flag read in between is dated by revenue alone
    from domains.evaluation import run_ranges

    later = date(2020, 5, 15)

    def read(conn, ticker, on):
        if on < FILED:
            return {}
        return {O1: later if on >= later else FILED}

    monkeypatch.setattr(run_ranges, "basis_flag_dates", read)
    conn = flag_db([(O1[0], "2019-12-01", O1[1], "revenue", later.isoformat()),
                    (O1[0], "2019-12-01", O1[1], "ebit", later.isoformat())])  # fmt: skip
    check = S.basis_flags_check(conn, ["AAA"], F, [2020])
    # the days come from the stored dates, so revenue's own filing day is not one of them
    assert kinds(check) == [("partial_quarter", date(2020, 5, 14))]
    assert check.failures == []
    assert check.differences[0].detail == f"read on {FILED}, quarter filed {later}"
    assert S.render_check(check)[-1] == (
        "3 checks, no difference (1 partial-quarter read, not a leak)"
    )


def test_a_flag_dated_after_the_day_it_was_read_is_still_look_ahead(monkeypatch):
    conn = one_flag(monkeypatch, appears=date(2020, 1, 1))  # own date FILED, after the day
    check = S.basis_flags_check(conn, ["AAA"], F, [2020])
    assert [d.kind for d in check.failures] == ["look_ahead"]


def test_a_flag_with_no_filing_behind_it_is_no_filing_not_a_date_mismatch(monkeypatch):
    conn = one_flag(monkeypatch, own=None)
    check = S.basis_flags_check(conn, ["AAA"], F, [2020])
    assert ("no_filing", F) in kinds(check)
    assert "date_mismatch" not in [d.kind for d in check.differences]
    assert check.differences[0].detail == f"stored {FILED}"
    assert "not point in time" in S.render_check(check)[-1]


@settings(max_examples=300, deadline=None)
@given(
    filed=st.sets(st.dates(date(2018, 1, 1), date(2027, 12, 31)), max_size=30),
    years=st.sets(st.integers(2019, 2026), min_size=1, max_size=8),
    final_on=st.dates(date(2019, 1, 1), date(2028, 1, 1)),
    seed=st.integers(0, 2**32 - 1),
)
def test_check_days_see_every_state_a_filings_only_reader_passes_through(
    filed, years, final_on, seed
):
    # any function of the set of filings public by a day: it may change at every filing
    def state(day):
        public = frozenset(f for f in filed if f <= day)
        return hash((seed, public)) % 7

    days = S.check_days(years, filed, final_on)
    assert days == sorted(set(days))
    # the span: from the day before January 1 of the first year (a filing on January 1 adds the
    # day before it) to December 31 of the last year, and always before the final day
    first = date(min(years), 1, 1) - timedelta(days=1)
    last = min(date(max(years), 12, 31), final_on - timedelta(days=1))
    assert all(first <= d <= last for d in days)
    start = date(min(years), 1, 1)
    if last < start:
        return
    span = [start + timedelta(days=k) for k in range((last - start).days + 1)]
    # every state held on a day of the years checked is read on some checked day, or is the
    # state of the final day itself, where the read and the final flags are one set
    seen = {state(d) for d in days} | {state(final_on)}
    assert {state(d) for d in span} <= seen
