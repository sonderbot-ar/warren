"""Backlog #785 item 5 part 2b: the track record on the scaled range, beside M9's two pools."""

import json
import math
from dataclasses import replace
from datetime import date

import pytest

from domains.evaluation import __main__ as cli
from domains.evaluation import ranges as R
from domains.evaluation import ranges_report as RR
from domains.evaluation import run_ranges as RN
from domains.evaluation import scaled_ranges as S
from domains.evaluation import track_record as T
from tests.evaluation.test_run_ranges import history
from tests.evaluation.test_track_record import ASOF, N, origin, q, summary, tr

OWN_FILED = date(2020, 6, 1)


def own_history(conn, count=13):
    """`count` warm-up TST origins in 2020, one horizon-1 quarter each (FY2017Q1 on), filed by
    2020-06-01: with 12 or more TST has a horizon-1 scale; it never has one at horizon 2."""
    for i in range(count):
        year, quarter = divmod(2017 * 4 + i, 4)
        rev = 100.0 * math.exp(0.02 * ((i % 5) - 2))
        origin(conn, date(2020, 1, 1 + i),
               [q(1, f"FY{year}Q{quarter + 1}", OWN_FILED, rev=rev,
                  end=f"{year}-{quarter * 3 + 3:02d}-28")])  # fmt: skip


@pytest.fixture
def scaled_company(company):
    history(company, "OTH")  # 25 OTH quarters per horizon 1–3: OTH has a scale everywhere
    own_history(company)
    # one scored origin: horizon 1 gets the scaled band, horizon 2 falls back (no TST scale)
    origin(company, date(2021, 3, 15), [q(1, "FY2021Q1"), q(2, "FY2021Q2", rev=104.0)])
    return company


def scaled_rows(conn, as_of="2021-03-15", h=None, item="revenue"):
    raw = RN.scored_origin_rows(conn, ASOF, R.load_pairs(conn), N, scaled=True)
    return [r for r in raw if r["subject_id"] == f"TST_{as_of}" and r["pool"] == "scaled"
            and r["item"] == item and (h is None or r["horizon"] == h)]  # fmt: skip


def test_without_the_flag_there_is_no_scaled_entry_and_the_new_fields_are_null(scaled_company):
    rec = tr(scaled_company)
    for row in rec.rows:
        for x in row.items.values():
            assert list(x.ranges) == ["pooled", "own"]
            assert all(h.fallback is None for h in x.ranges.values())
    for s in rec.summaries:
        assert list(s.ranges) == ["pooled", "own"]
        for c in s.ranges.values():
            assert (c.n_fallback, c.n_fallback_by_origin, c.without_fallback,
                    c.others_n_fallback) == (None, None, None, None)  # fmt: skip
    assert "scaled_included" not in [n.code for n in rec.notes]
    assert "Scaled" not in T.render(rec)


def test_with_the_flag_pooled_and_own_are_unchanged(scaled_company):
    plain, both = tr(scaled_company), tr(scaled_company, scaled=True)
    assert [r.period for r in plain.rows] == [r.period for r in both.rows]
    for a, b in zip(plain.rows, both.rows, strict=True):
        for item in T.ITEMS:
            assert {p: b.items[item].ranges[p] for p in R.POOLS} == a.items[item].ranges
            assert replace(b.items[item], ranges={}) == replace(a.items[item], ranges={})
    for a, b in zip(plain.summaries, both.summaries, strict=True):
        assert {p: b.ranges[p] for p in R.POOLS} == a.ranges
        assert list(b.ranges) == ["pooled", "own", "scaled"]
    assert [n for n in both.notes if n.code != "scaled_included"] == plain.notes


def test_a_scaled_row_carries_the_scaled_band_and_a_fallback_row_the_pooled_one(scaled_company):
    rec = tr(scaled_company, scaled=True)
    by_h = {r.horizon: r for r in rec.rows if r.made_on == date(2021, 3, 15)}
    (h1,) = scaled_rows(scaled_company, h=1)
    (h2,) = scaled_rows(scaled_company, h=2)
    assert h1["fallback"] is False and h2["fallback"] is True
    one = by_h[1].items["revenue"].ranges
    assert one["scaled"].fallback is False and one["pooled"].fallback is None
    assert (one["scaled"].p10, one["scaled"].p90) == (h1["p10"], h1["p90"])
    assert (one["scaled"].p10, one["scaled"].p90) != (one["pooled"].p10, one["pooled"].p90)
    two = by_h[2].items["revenue"].ranges
    assert two["scaled"].fallback is True
    assert (two["scaled"].p10, two["scaled"].p90) == (two["pooled"].p10, two["pooled"].p90)
    assert two["scaled"].held == two["pooled"].held


def test_the_scaled_band_is_the_scaled_rules_own(scaled_company):
    (subject,) = [s for s in R.origin_subjects(scaled_company)
                  if s.subject_id == "TST_2021-03-15"]  # fmt: skip
    pairs = [p for p in R.load_pairs(scaled_company)]
    want = {(r["horizon"], r["item"]): r for r in S.subject_rows(subject, pairs, N)}
    rec = tr(scaled_company, scaled=True)
    (row,) = [r for r in rec.rows if r.made_on == date(2021, 3, 15) and r.horizon == 1]
    for item in T.ITEMS:
        held = row.items[item].ranges["scaled"]
        assert (held.p10, held.p90) == (want[(1, item)]["p10"], want[(1, item)]["p90"])


def test_the_cell_counts_fallback_rows_and_gives_the_scaled_rows_alone(scaled_company):
    c = summary(tr(scaled_company, scaled=True), "revenue", None).ranges["scaled"]
    assert c.n_rows == 2 and c.n_fallback == 1 and c.n_fallback_by_origin == 1
    w = c.without_fallback
    assert w["n_rows"] == 1 and w["inside"] + w["below"] + w["above"] == 1
    assert w["missing"].code == "few_scored" and w["verdict"] is None
    assert w["share"] == RR.cover(RR.scored(scaled_rows(scaled_company, h=1))).share
    assert c.others_n_fallback == 0  # OTH has no rolling-test rows here
    one = summary(tr(scaled_company, scaled=True), "revenue", 1).ranges["scaled"]
    assert (one.n_rows, one.n_fallback, one.without_fallback["n_rows"]) == (1, 0, 1)
    two = summary(tr(scaled_company, scaled=True), "revenue", 2).ranges["scaled"]
    assert (two.n_rows, two.n_fallback, two.without_fallback["n_rows"]) == (1, 1, 0)
    assert two.without_fallback["share"] is None


def test_without_fallback_inside_below_and_above_add_up_with_the_fallback_rows(scaled_company):
    rec = tr(scaled_company, scaled=True)
    for s in rec.summaries:
        c = s.ranges["scaled"]
        w = c.without_fallback
        assert w["n_rows"] + c.n_fallback == c.n_rows
        held = [r.items[s.item].ranges["scaled"] for r in rec.rows
                if (s.horizon is None or r.horizon == s.horizon)
                and r.items[s.item].ranges["scaled"].held]  # fmt: skip
        fb = [h for h in held if h.fallback]
        for k in ("inside", "below", "above"):
            assert w[k] + sum(h.held == k for h in fb) == getattr(c, k)


def test_the_two_screens_agree_on_the_scaled_share_and_fallback_count(scaled_company):
    # a second scored origin repeating the horizon-1 forecast: deduplicated once, by origin twice
    origin(scaled_company, date(2021, 3, 20), [q(1, "FY2021Q1"), q(2, "FY2021Q2", rev=104.0)])
    pairs = R.load_pairs(scaled_company)
    rows = RN.scored_origin_rows(scaled_company, ASOF, pairs, N, scaled=True)
    cells = RN.coverage_cells(rows, "TST", ASOF, None, (*R.POOLS, RN.SCALED))
    rec = tr(scaled_company, scaled=True)
    for item in T.ITEMS:
        (screen,) = [c for c in cells if (c.pool, c.scope, c.item) == ("scaled", "company", item)]
        mine = summary(rec, item, None).ranges["scaled"]
        assert screen.share == mine.share_by_origin
        assert screen.n_fallback == mine.n_fallback_by_origin == 2
        assert mine.n_fallback == 1  # deduplicated: the repeat is one row
        (pooled,) = [c for c in cells if (c.pool, c.scope, c.item) == ("pooled", "company", item)]
        assert pooled.share == summary(rec, item, None).ranges["pooled"].share_by_origin


def test_warm_up_and_no_history_on_the_scaled_entry(company):
    history(company, "OTH", count=5)  # too few misses for any range
    origin(company, date(2020, 11, 1), [q(1, "FY2020Q3", date(2021, 1, 20))])
    origin(company, date(2021, 2, 1), [q(1, "FY2021Q1")])
    rec = tr(company, scaled=True)
    held = {r.made_on: r.items["revenue"].ranges["scaled"] for r in rec.rows}
    assert held[date(2020, 11, 1)].missing.code == "warm_up"
    gap = held[date(2021, 2, 1)]
    assert gap.missing.code == "no_history" and gap.fallback is None and gap.held is None
    assert gap.missing.params == {"pool": "scaled", "min_errors": S.MIN_POOL}


def test_the_note_is_sent_only_with_the_flag_and_counts_fallback_rows(scaled_company):
    (note,) = [n for n in tr(scaled_company, scaled=True).notes if n.code == "scaled_included"]
    assert note.params == {"fallback_pool": "pooled", "min_own_pairs": S.MIN_OWN_PAIRS,
                           "min_own_quarters": S.MIN_OWN_QUARTERS, "min_pool": S.MIN_POOL,
                           "n_fallback_rows": 2}  # fmt: skip  # h2 revenue and EBIT
    assert "pooled range stood in" in note.text


def test_to_dict_and_the_text_carry_the_scaled_columns(scaled_company):
    rec = tr(scaled_company, scaled=True)
    d = json.loads(json.dumps(rec.to_dict()))
    cell = d["summaries"][0]["ranges"]["scaled"]
    assert set(cell["without_fallback"]) == {"inside", "below", "above", "n_rows", "n_quarters",
                                             "share", "verdict", "missing"}  # fmt: skip
    assert d["headline"] == {"horizon": None, "pool": "pooled"}
    text = T.render(rec)
    assert "Scaled range held | Scaled, without fallback |" in text
    assert "(fallback)" in text and "Scaled range, Wilson 90%" in text


def test_the_command_passes_scaled(scaled_company, monkeypatch, capsys):
    seen = {}
    want = tr(scaled_company, scaled=True)

    def fake(conn, ticker, as_of, scaled=False):
        seen["scaled"] = scaled
        return want

    monkeypatch.setattr(T, "track_record", fake)
    monkeypatch.setattr(cli, "get_db_connection", lambda: _Ctx(scaled_company))
    monkeypatch.setattr(cli, "apply_migrations", lambda conn: None)
    args = cli.build_parser().parse_args(["track-record", "--ticker", "TST", "--scaled"])
    assert args.func(args) == 0 and seen["scaled"] is True
    assert "Scaled range held" in capsys.readouterr().out


class _Ctx:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self.conn

    def __exit__(self, *a):
        return False
