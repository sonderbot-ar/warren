"""Backlog #785 item 5 part 2c: the scaled range stored beside M9's two pools, and reproduced."""

import json
import math
import sqlite3
from datetime import date

import pytest

from domains.evaluation import __main__ as cli
from domains.evaluation import ranges as R
from domains.evaluation import ranges_report as RR
from domains.evaluation import run_ranges as RN
from domains.evaluation import scaled_ranges as S
from shared_kernel.database import MIGRATIONS_DIR, apply_migrations, current_schema_version
from tests.evaluation.test_track_record import origin, q
from tests.evaluation.test_track_record_scaled import own_history
from tests.shared_kernel.migration_helpers import versions_after

ACTUALS = date(2021, 7, 1)
TODAY = date(2021, 7, 2)
N = 200
KEY = ("subject_kind", "subject_id", "variant", "pool", "item", "period")


def oth_history(conn, count=25):
    """25 OTH origins, one horizon-1 quarter each, misses about three times TST's, filed by
    2020-06-01: OTH has a scale, and its misses are moved to TST's smaller one."""
    conn.execute("INSERT INTO companies (cik, ticker, name) VALUES ('0000000999', 'OTH', 'O')")
    for i in range(count):
        year, quarter = divmod(2015 * 4 + i, 4)
        rev = 100.0 * math.exp(0.03 * ((i % 5) - 2))
        origin(conn, date(2019, 1, 1 + i),
               [q(1, f"FY{year}Q{quarter + 1}", date(2020, 6, 1), rev=rev, ebit=9.0 + i % 3,
                  end=f"{year}-{quarter * 3 + 3:02d}-28")], ticker="OTH")  # fmt: skip


@pytest.fixture
def db(company):
    oth_history(company)
    own_history(company)
    origin(company, date(2021, 3, 15), [q(1, "FY2021Q1", rev=97.0), q(2, "FY2021Q2", rev=104.0)])
    return company


def rows_of(conn, build_id, pool=None):
    sql = "SELECT * FROM range_results WHERE build_id = ?" + (" AND pool = ?" if pool else "")
    args = (build_id, pool) if pool else (build_id,)
    return {tuple(r[k] for k in KEY): dict(r) for r in conn.execute(sql, args)}


def build(conn, scaled=True):
    return R.run_build(conn, ACTUALS, n=N, today=TODAY, scaled=scaled)


# -- Step 1: the build ------------------------------------------------------------------------


def test_a_build_stores_three_pools_and_says_so(db):
    b = build(db)
    pools = {r[0] for r in db.execute("SELECT DISTINCT pool FROM range_results")}
    assert pools == {"pooled", "own", "scaled"}
    notes = json.loads(db.execute("SELECT notes FROM range_builds").fetchone()[0])
    assert notes["pools"] == ["pooled", "own", "scaled"]
    assert R.build_pools(json.dumps(notes)) == R.STORED_POOLS
    assert R.POOLS == ("pooled", "own")  # M9's two stay the screens' and the report's
    assert rows_of(db, b, "scaled")


def test_the_scaled_rows_are_the_methods_own(db):
    b = build(db)
    stored = rows_of(db, b, "scaled")
    pairs = R.pairs_as_of(db, ACTUALS)
    want = [r for s in R.origin_subjects(db) for r in S.subject_rows(s, pairs, N)]
    assert len(want) == len(stored)
    for w in want:
        r = stored[tuple(w[k] for k in KEY)]
        for k in ("p10", "p50", "p90", "forecast", "n_errors", "n_quarters", "status",
                  "actual", "actual_revenue", "horizon", "left_out"):  # fmt: skip
            assert r[k] == w[k], k
        sc = w["scale"]
        assert (r["scale"], r["scale_raw"], r["scale_pairs"], r["scale_quarters"]) == (
            (sc.value, sc.raw, sc.n_pairs, sc.n_quarters) if sc else (None,) * 4
        )
        assert r["seed"] == R.range_seed(f"{w['subject_id']}:baseline", "scaled")


def test_a_scored_origin_has_a_scaled_band_and_a_gap_where_it_has_no_scale(db):
    stored = rows_of(db, build(db), "scaled")
    h1 = stored[("origin", "TST_2021-03-15", "baseline", "scaled", "revenue", "FY2021Q1")]
    assert h1["status"] == "ok" and h1["p10"] < 100.0 < h1["p90"]
    assert h1["scale"] >= S.FLOOR["revenue"] and h1["scale_pairs"] == 13
    assert h1["n_errors"] == 38 and h1["left_out"] == 0
    h2 = stored[("origin", "TST_2021-03-15", "baseline", "scaled", "revenue", "FY2021Q2")]
    assert h2["status"] == "no_history" and h2["p10"] is None
    assert (h2["scale"], h2["scale_raw"], h2["scale_pairs"], h2["scale_quarters"]) == (None,) * 4
    assert (h2["n_errors"], h2["left_out"]) == (0, 0)
    # the scaled band is narrower than the pooled one: OTH's misses were moved to TST's size
    pooled = rows_of(db, build(db, scaled=False), "pooled")
    p1 = pooled[("origin", "TST_2021-03-15", "baseline", "pooled", "revenue", "FY2021Q1")]
    assert h1["p90"] - h1["p10"] < p1["p90"] - p1["p10"]


def test_pooled_and_own_rows_are_the_same_with_or_without_the_scaled_pool(db):
    three, two = build(db), build(db, scaled=False)
    a, b = rows_of(db, three), rows_of(db, two)
    assert {k for k in a if k[3] != "scaled"} == set(b)
    for k, r in b.items():
        assert {c: v for c, v in a[k].items() if c != "build_id"} == {
            c: v for c, v in r.items() if c != "build_id"
        }
        assert all(r[c] is None for c in R.SCALE_COLUMNS)
    notes = json.loads(db.execute("SELECT notes FROM range_builds WHERE build_id = ?",
                                  (two,)).fetchone()[0])  # fmt: skip
    assert notes["pools"] == ["pooled", "own"]


def test_stored_rows_leave_the_screens_rows_as_they_were(db):
    pairs = R.pairs_as_of(db, ACTUALS)
    (s,) = [s for s in R.origin_subjects(db) if s.subject_id == "TST_2021-03-15"]
    plain = S.subject_rows(s, pairs, N)
    assert isinstance(plain[0]["scale"], S.Scale) and "tail" in plain[0]
    assert "seed" not in plain[0] and "run_id" not in plain[0]
    raw = RN.scored_origin_rows(db, ACTUALS, R.load_pairs(db), N, scaled=True)
    scaled = [r for r in raw if r["pool"] == "scaled"]
    new = {"scale_raw", "scale_pairs", "scale_quarters"}  # `left_out` was there before
    assert scaled and all(not new & set(r) for r in scaled)
    assert all("seed" not in r for r in scaled)


def test_the_m9_report_reads_the_same_on_a_three_pool_build(db, monkeypatch):
    monkeypatch.setattr(RR, "ROLLING_FROM", date(2019, 1, 1))
    three, two = build(db), build(db, scaled=False)
    a = RR.render(db, three).replace(three, "B")
    b = RR.render(db, two).replace(two, "B")
    assert "scaled" not in b
    assert a.split("\n")[3:] == b.split("\n")[3:]  # the heading lines carry the build's notes


# -- the migration -----------------------------------------------------------------------------


def test_0027_keeps_a_stored_two_pool_build_and_widens_the_pool_check(tmp_path):
    conn = sqlite3.connect(tmp_path / "w.db")
    conn.row_factory = sqlite3.Row
    older = tmp_path / "older"
    older.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if int(path.name[:4]) <= 26:
            (older / path.name).write_text(path.read_text())
    apply_migrations(conn, older)
    assert current_schema_version(conn) == 26
    conn.execute("INSERT INTO companies (cik, ticker, name) VALUES ('0000000123', 'TST', 'T')")
    conn.execute("INSERT INTO ingest_runs (run_id, cik, companyfacts_sha256, concept_map_sha256, "
                 "facts_kept, facts_new) VALUES (1, '0000000123', 'x', 'y', 0, 0)")  # fmt: skip
    conn.execute(
        "INSERT INTO runs (run_id, cik, ticker, as_of, code_version, ingest_run_id, "
        "concept_map_sha256, price_fetch_sha256, index_fetch_sha256, yield_fetch_sha256) "
        "VALUES ('r', '0000000123', 'TST', '2021-01-01', 'v', 1, 'a', 'b', 'c', 'd')"
    )
    conn.execute("INSERT INTO range_builds (build_id, code_version, actuals_as_of, "
                 "errors_sha256, notes) VALUES ('b', 'v', '2021-07-01', 'h', '{}')")  # fmt: skip
    old = (
        "b",
        "origin",
        "TST_2021-01-01",
        "r",
        "2021-01-01",
        "baseline",
        "pooled",
        "revenue",
        "FY2021Q1",
        "2021-03-31",
        1,
        100.0,
        25,
        20,
        95.5,
        100.0,
        104.25,
        101.0,
        101.0,
        7,
        "ok",
    )
    conn.execute(f"INSERT INTO range_results VALUES ({', '.join('?' * len(old))})", old)
    conn.commit()
    assert apply_migrations(conn) == versions_after(26)
    row = conn.execute("SELECT * FROM range_results").fetchone()
    assert tuple(row)[: len(old)] == old
    assert all(row[c] is None for c in R.SCALE_COLUMNS)
    cols = ", ".join(("build_id", *R.RESULT_COLUMNS))
    new = (*old[:6], "scaled", *old[7:], 0.02, 0.015, 13, 9, 0)
    conn.execute(f"INSERT INTO range_results ({cols}) VALUES ({', '.join('?' * len(new))})", new)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(f"INSERT INTO range_results ({cols}) VALUES "
                     f"({', '.join('?' * len(new))})", (*new[:6], "other", *new[7:]))  # fmt: skip
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


# -- Step 2: reproduce ------------------------------------------------------------------------
# The hand-made origins have no filings, so `reproduce_build`'s first half (scoring each origin
# again on its run) cannot run on them; `reproduce_rows` is its second half, the range rows.
# Test Corp's real builds go through the whole `reproduce_build` in test_ranges_report.py.


def rows_check(conn, build_id):
    row = conn.execute("SELECT * FROM range_builds WHERE build_id = ?", (build_id,)).fetchone()
    return R.reproduce_rows(conn, row)


def _scaled_ok_rowid(conn, build_id):
    return conn.execute(
        "SELECT MIN(rowid) FROM range_results WHERE build_id = ? AND pool = 'scaled' "
        "AND status = 'ok'", (build_id,)).fetchone()[0]  # fmt: skip


def test_a_three_pool_build_reproduces(db):
    b = build(db)
    check = rows_check(db, b)
    assert check.ok, check.mismatches[:3]
    assert check.rows_checked == len(rows_of(db, b))


@pytest.mark.parametrize(
    "change, column",
    [
        ("p90 = p90 + 0.01", "p90"),
        ("scale = scale + 1e-6", "scale"),  # below the money tolerance: the RATIO check
        ("scale_raw = scale_raw - 1e-6", "scale_raw"),
        ("left_out = left_out + 1", "left_out"),
        ("scale_pairs = scale_pairs + 1", "scale_pairs"),
        ("seed = seed + 1", "seed"),
    ],
)
def test_a_changed_scaled_row_is_a_mismatch(db, change, column):
    b = build(db)
    with db:
        db.execute(f"UPDATE range_results SET {change} WHERE rowid = ?", (_scaled_ok_rowid(db, b),))
    mismatches = rows_check(db, b).mismatches
    assert len(mismatches) == 1 and f" {column}: stored" in mismatches[0]


def test_a_missing_or_extra_scaled_row_is_a_mismatch(db):
    b = build(db)
    with db:
        db.execute("DELETE FROM range_results WHERE rowid = ?", (_scaled_ok_rowid(db, b),))
    assert any("range rows differ" in m for m in rows_check(db, b).mismatches)
    two = build(db, scaled=False)
    with db:  # a scaled row on a build whose notes name two pools
        db.execute(
            "INSERT INTO range_results SELECT ?, subject_kind, subject_id, run_id, as_of, variant, "
            "'scaled', item, period, period_end, horizon, forecast, n_errors, n_quarters, p10, "
            "p50, p90, actual, actual_revenue, seed, status, scale, scale_raw, scale_pairs, "
            "scale_quarters, left_out FROM range_results WHERE build_id = ? AND pool = 'pooled' "
            "LIMIT 1", (two, two))  # fmt: skip
    assert any("range rows differ" in m for m in rows_check(db, two).mismatches)


def test_a_build_made_before_the_scaled_pool_reproduces_as_before(db):
    two = build(db, scaled=False)
    with db:  # an M9 build's notes, as stored before #785 part 2c
        db.execute("UPDATE range_builds SET notes = ? WHERE build_id = ?",
                   (json.dumps({"n_samples": N, "guidance_sha256": None}), two))  # fmt: skip
    assert R.build_pools(db.execute("SELECT notes FROM range_builds WHERE build_id = ?",
                                    (two,)).fetchone()[0]) == R.POOLS  # fmt: skip
    check = rows_check(db, two)
    assert check.ok and check.rows_checked == len(rows_of(db, two))


def test_notes_naming_an_unknown_pool_are_a_mismatch(db):
    b = build(db)
    with db:
        db.execute("UPDATE range_builds SET notes = ? WHERE build_id = ?",
                   (json.dumps({"n_samples": N, "pools": ["pooled", "other"]}), b))  # fmt: skip
    (m,) = rows_check(db, b).mismatches
    assert "other" in m
    with pytest.raises(R.RangeError):
        R.build_pools(json.dumps({"pools": []}))


def test_the_command_builds_two_pools_with_no_scaled(db, monkeypatch, capsys):
    class Same:
        def __enter__(self):
            return db

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(cli, "get_db_connection", Same)
    run_build = R.run_build
    seen = []
    monkeypatch.setattr(R, "run_build", lambda conn, _d, batch, guides, sha, **kw: (
        seen.append(kw), run_build(conn, ACTUALS, batch, guides, sha, n=N, today=TODAY, **kw)
    )[1])  # fmt: skip
    monkeypatch.setattr(cli, "PROJECT_ROOT", __import__("pathlib").Path("/tmp/warren-cli-test"))
    assert cli.main(["ranges", "test", "--no-scaled"]) == 0
    assert cli.main(["ranges", "test"]) == 0
    assert seen == [{"scaled": False}, {"scaled": True}]


# -- Step 3: the reports ----------------------------------------------------------------------


def test_the_scaled_report_says_whether_its_rows_are_the_stored_ones(db):
    b = build(db)
    rows = S.scaled_rolling_rows(db, b, N)
    assert rows  # the 2021 origin is on the rolling test
    line = S.stored_match(db, b, rows)
    assert line.startswith(f"Stored scaled rows on this test: {len(rows)};") and line.endswith(
        "yes."
    )
    assert line in S.render(db, b, rows)
    with db:
        db.execute("UPDATE range_results SET p50 = p50 + 0.01 WHERE rowid = ?",
                   (_scaled_ok_rowid(db, b),))  # fmt: skip
    assert "**no**" in S.stored_match(db, b, rows)
    assert S.stored_match(db, b, rows[1:]).endswith("run `ranges reproduce` on the build.")
    two = build(db, scaled=False)
    assert S.stored_match(db, two, rows) is None
    assert "Stored scaled rows" not in S.render(db, two, rows)


def test_stored_rows_put_each_scale_field_in_its_own_column(db, monkeypatch):
    """From the #812 gatekeeper: the fixture's pairs are one per quarter, so pairs and quarters
    were equal there; distinct values show each field lands in its own column."""
    (s,) = [s for s in R.origin_subjects(db) if s.subject_id == "TST_2021-03-15"]
    sc = S.Scale(value=0.02, raw=0.015, n_pairs=13, n_quarters=9)
    real = S.subject_rows
    monkeypatch.setattr(S, "subject_rows", lambda *a: [
        r | {"scale": sc, "left_out": 4} for r in real(*a)])  # fmt: skip
    (row, *_) = S.stored_rows(s, R.pairs_as_of(db, ACTUALS), N)
    assert {c: row[c] for c in R.SCALE_COLUMNS} == {
        "scale": 0.02,
        "scale_raw": 0.015,
        "scale_pairs": 13,
        "scale_quarters": 9,
        "left_out": 4,
    }
