"""Each revenue-part filing's own period as the SEC states it (backlog #719 item 2)."""

import gzip
import json
import sqlite3
from dataclasses import asdict

import pytest

from domains.fundamentals.fsn_client import Filtered, cached_path
from domains.fundamentals.revenue_parts import backfill_filings, load_file
from shared_kernel.database import (
    MIGRATIONS_DIR,
    apply_migrations,
    current_schema_version,
    get_db_connection,
)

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
    assert apply_migrations(conn) == [26]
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
