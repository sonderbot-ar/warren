"""Each revenue-part filing's own period as the SEC states it (backlog #719 item 2)."""

import gzip
import json
import sqlite3
from dataclasses import asdict
from datetime import date, timedelta

import pytest

from domains.fundamentals import __main__ as cli
from domains.fundamentals import revenue_parts as rp
from domains.fundamentals.fsn_client import Filtered, cached_path
from domains.fundamentals.revenue_parts import Row, backfill_filings, load_file
from shared_kernel.database import (
    MIGRATIONS_DIR,
    apply_migrations,
    current_schema_version,
    get_db_connection,
)
from tests.shared_kernel.migration_helpers import versions_after

CIK = "0000320193"
ADSH = "0000320193-19-000119"


@pytest.fixture
def conn(tmp_path):
    with get_db_connection(tmp_path / "w.db") as c:
        apply_migrations(c)
        yield c


def _sub(adsh=ADSH, form="10-K", period="20190930", fy="2019", fp="FY", filed="20191031"):
    return {"adsh": adsh, "cik": "320193", "form": form, "period": period, "fy": fy, "fp": fp,
            "filed": filed}  # fmt: skip


def _num(adsh=ADSH, ddate="20190930", value="260174000000"):
    return {"adsh": adsh, "tag": "Revenues", "version": "us-gaap/2019", "ddate": ddate,
            "qtrs": "4", "uom": "USD", "dimh": "0x00000000", "iprx": "0", "value": value,
            "dimn": "0", "dcml": "-6"}  # fmt: skip


def _filtered(name, subs, nums):
    return Filtered(
        name=name, url=f"https://example/{name}.zip", sha256="ab" * 32, size=10,
        fetched_at="2026-12-01T00:00:00Z", ciks=[320193], tags=["Revenues"],
        subs=subs, nums=nums, dims=[],
    )  # fmt: skip


def _filings(conn):
    return [
        tuple(r)
        for r in conn.execute(
            "SELECT accession_no, cik, form, filed_at, period, fy, fp, source_file "
            "FROM revenue_part_filings ORDER BY accession_no"
        )
    ]


def test_0026_applies_to_a_version_25_database(tmp_path):
    conn = sqlite3.connect(tmp_path / "w.db")
    older = tmp_path / "older"
    older.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if int(path.name[:4]) <= 25:
            (older / path.name).write_text(path.read_text())
    apply_migrations(conn, older)
    assert current_schema_version(conn) == 25
    assert apply_migrations(conn) == versions_after(25)
    conn.execute("INSERT INTO revenue_part_files VALUES ('f', 'u', 's', 1, 't', 0)")
    row = ("a", CIK, "10-K", "2019-10-31", "2019-09-30", 2019, "FY", "f")
    conn.execute("INSERT INTO revenue_part_filings VALUES (?,?,?,?,?,?,?,?)", row)
    with pytest.raises(sqlite3.IntegrityError):  # one row per filing
        conn.execute("INSERT INTO revenue_part_filings VALUES (?,?,?,?,?,?,?,?)", row)
    with pytest.raises(sqlite3.IntegrityError):  # only the four forms Warren loads
        conn.execute(
            "INSERT INTO revenue_part_filings VALUES (?,?,'8-K',?,?,?,?,?)", row[:2] + row[3:]
        )


def test_load_stores_the_sub_period_fy_and_fp_once(conn):
    f = _filtered("2019q4_notes", [_sub()], [_num()])
    load_file(conn, f)
    load_file(conn, f)
    assert _filings(conn) == [
        (ADSH, CIK, "10-K", "2019-10-31", "2019-09-30", 2019, "FY", "2019q4_notes")
    ]


def test_a_filing_with_no_facts_is_stored_and_blank_fields_are_null(conn):
    part3 = _sub("0000320193-20-000001", "10-K/A", fy="", fp="", filed="20200115")
    load_file(conn, _filtered("2020q1_notes", [part3], []))
    assert _filings(conn) == [
        (
            "0000320193-20-000001",
            CIK,
            "10-K/A",
            "2020-01-15",
            "2019-09-30",
            None,
            None,
            "2020q1_notes",
        )
    ]


def test_an_unreadable_period_is_not_stored(conn):
    load_file(conn, _filtered("2019q4_notes", [_sub(period="")], [_num()]))
    load_file(conn, _filtered("2019q3_notes", [_sub("x", period="2019093")], []))
    assert _filings(conn) == []


def test_the_file_that_holds_the_facts_names_the_filing(conn):
    # the month file loads first with the facts; the quarter's zip repeats the filing later
    load_file(conn, _filtered("2019_10_notes", [_sub()], [_num()]))
    load_file(conn, _filtered("2019q4_notes", [_sub()], [_num(value="999")]))
    assert [r[-1] for r in _filings(conn)] == ["2019_10_notes"]


def test_a_filing_with_no_facts_keeps_the_first_file_until_facts_arrive(conn):
    load_file(conn, _filtered("2019_10_notes", [_sub()], []))
    load_file(conn, _filtered("2019_11_notes", [_sub()], []))
    assert [r[-1] for r in _filings(conn)] == ["2019_10_notes"]
    load_file(conn, _filtered("2019q4_notes", [_sub()], [_num()]))
    assert [r[-1] for r in _filings(conn)] == ["2019q4_notes"]


def _cache(tmp_path, filtered):
    path = cached_path(filtered.name, tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt") as fh:
        json.dump(asdict(filtered), fh)


def test_backfill_reads_the_cache_and_lists_a_missing_copy(conn, tmp_path):
    f = _filtered("2019q4_notes", [_sub()], [_num()])
    load_file(conn, f)
    load_file(conn, _filtered("2020q1_notes", [], []))
    conn.execute("DELETE FROM revenue_part_filings")
    _cache(tmp_path / "fsn", f)
    assert backfill_filings(conn, tmp_path / "fsn") == ["2020q1_notes"]
    assert [r[0] for r in _filings(conn)] == [ADSH]
    assert backfill_filings(conn, tmp_path / "fsn") == ["2020q1_notes"]  # twice adds nothing
    assert len(_filings(conn)) == 1


# -- the own period in the same-day order (Step 2) ----------------------------------------------

DAY = date(2024, 11, 1)


def _rows_of(acc, form, *ends, cik=CIK):
    return [
        Row(cik, acc, form, DAY, "us-gaap:Revenues", date.fromisoformat(end), 4, "", 100.0, -6)
        for end in ends
    ]


def _later(rows, periods=None):
    return {r.accession_no for r in rp._tiered(rows, periods) if r.tier}


FY24, FY23 = date(2024, 9, 30), date(2023, 9, 30)


def test_the_sec_period_orders_an_amendment_whose_rows_stop_at_a_comparative():
    # the 10-K/A restates only last year's comparative: its rows' latest end is FY23, so the old
    # rule saw another own period; the SEC says it amends the FY24 10-K
    rows = [
        *_rows_of("k", "10-K", "2024-09-30", "2023-09-30"),
        *_rows_of("ka", "10-K/A", "2023-09-30"),
    ]
    assert _later(rows) == set()
    assert _later(rows, {"k": FY24, "ka": FY24}) == {"ka"}


def test_the_sec_period_keeps_an_amendment_of_another_year_apart():
    # same latest end in the rows, but the 10-K/A amends last year's 10-K
    rows = [*_rows_of("k", "10-K", "2024-09-30"), *_rows_of("ka", "10-K/A", "2024-09-30")]
    assert _later(rows) == {"ka"}
    assert _later(rows, {"k": FY24, "ka": FY23}) == set()


def test_a_day_missing_one_sec_period_falls_back_for_every_filing_that_day():
    rows = [
        *_rows_of("k", "10-K", "2024-09-30", "2023-09-30"),
        *_rows_of("ka", "10-K/A", "2023-09-30"),
    ]
    assert _later(rows, {"k": FY24}) == set()  # both inferred: FY24 against FY23
    rows = [*_rows_of("k", "10-K", "2024-09-30"), *_rows_of("ka", "10-K/A", "2024-09-30")]
    assert _later(rows, {"ka": FY23}) == {"ka"}  # both inferred: FY24 against FY24
    # a filing of another day with a period changes nothing here
    assert _later(rows, {"ka": FY23, "other": FY23}) == {"ka"}


def _store(conn, rows, periods):
    conn.execute("INSERT OR IGNORE INTO revenue_part_files VALUES ('f', 'u', 's', 1, 't', 0)")
    conn.executemany(
        "INSERT INTO revenue_part_facts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'f')",
        [
            (r.cik, r.accession_no, r.form, r.filed_at.isoformat(), r.xbrl_concept,
             r.period_end.isoformat(), r.quarters, r.segments, 0, r.value, r.decimals)
            for r in rows
        ],
    )  # fmt: skip
    conn.executemany(
        "INSERT INTO revenue_part_filings VALUES (?, ?, ?, ?, ?, NULL, NULL, 'f')",
        [(a, CIK, form, DAY.isoformat(), p) for a, form, p in periods],
    )


def test_rows_read_the_stored_periods_and_nothing_before_the_filing_date(conn):
    rows = [
        *_rows_of("k", "10-K", "2024-09-30", "2023-09-30"),
        *_rows_of("ka", "10-K/A", "2023-09-30"),
    ]
    _store(conn, rows, [("k", "10-K", "2024-09-30"), ("ka", "10-K/A", "2024-09-30")])
    assert {r.accession_no for r in rp._rows(conn, [CIK], DAY) if r.tier} == {"ka"}
    assert rp._rows(conn, [CIK], DAY - timedelta(days=1)) == []


def test_period_checks_list_a_difference_a_missing_period_and_an_odd_date(conn):
    rows = [
        *_rows_of("k", "10-K", "2024-09-30"),
        *_rows_of("ka", "10-K/A", "2023-09-30"),
        *_rows_of("q", "10-Q", "2024-06-30"),
    ]
    _store(conn, rows, [("k", "10-K", "2024-09-28"), ("ka", "10-K/A", "2023-09-30")])
    checks = rp.period_checks(conn)
    assert [(c["accession_no"], c["period_end"], c["period"]) for c in checks["differs"]] == [
        ("k", "2024-09-30", "2024-09-28")
    ]
    assert [(c["accession_no"], c["period_end"]) for c in checks["missing"]] == [
        ("q", "2024-06-30")
    ]
    assert [c["accession_no"] for c in checks["not_month_end"]] == ["k"]


def test_the_filings_command_backfills_and_reports(conn, tmp_path, monkeypatch, capsys):
    f = _filtered("2019q4_notes", [_sub()], [_num()])
    load_file(conn, f)
    conn.execute("DELETE FROM revenue_part_filings")
    conn.commit()
    _cache(tmp_path / "fsn", f)
    monkeypatch.setattr(cli, "get_db_connection", lambda: conn)
    monkeypatch.setattr(cli, "backfill_filings", lambda c: backfill_filings(c, tmp_path / "fsn"))
    assert cli.main(["revenue-parts", "filings", "--backfill", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {
        "stored": 1,
        "uncached_files": [],
        "differs": [],
        "missing": [],
        "not_month_end": [],
    }
