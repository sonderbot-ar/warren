"""0006 rebuilds `prices` and `yields` keyed by their download, and keeps every row it copies
(backlog #8, from the M2.1 gatekeeper's review of PR #7)."""

import sqlite3
from datetime import date

import pytest

from domains.market.prices import raw_close
from domains.market.store import pin_fetches
from domains.market.yields import risk_free_rate
from shared_kernel.database import (
    apply_migrations,
    current_schema_version,
    get_db_connection,
    list_migrations,
)
from tests.shared_kernel.migration_helpers import migrations_upto, rows, schema, tables

RUN = "TST_2020-09-01_1"

# v5 rows: fetch 1 is the company's prices, 2 the index's, 3 the 10-year yield
FETCHES = [
    (1, "yahoo", "TST", "2020-09-03T05:00:00Z", "2020-08-28", "2020-09-01", 3, "p1"),
    (2, "yahoo", "^GSPC", "2020-09-03T05:00:00Z", "2020-08-28", "2020-09-01", 1, "i1"),
    (3, "fred", "DGS10", "2020-09-03T05:00:00Z", "2020-08-28", "2020-09-01", 2, "y1"),
]
PRICES = [
    ("TST", "2020-08-28", 124.81, 123.9, 187630000, None, 1),
    ("TST", "2020-08-31", 129.04, 128.1, None, 4.0, 1),  # no volume; a 4-for-1 split that day
    ("TST", "2020-09-01", 134.18, 133.2, 151948100, None, 1),
    ("^GSPC", "2020-09-01", 3526.65, 3526.65, 4083110000, None, 2),
]
YIELDS = [("DGS10", "2020-08-28", 0.74, 3), ("DGS10", "2020-09-01", 0.68, 3)]

NEW_FETCHES = [
    (4, "yahoo", "TST", "2020-09-04T05:00:00Z", "2020-08-28", "2020-09-02", 1, "p2"),
    (5, "fred", "DGS10", "2020-09-04T05:00:00Z", "2020-08-28", "2020-09-02", 1, "y2"),
]


def _add_fetches(conn, rows):
    conn.executemany(
        "INSERT INTO market_fetches (fetch_id, source, symbol, fetched_at, first_date, "
        "last_date, row_count, content_sha256) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )


PRICE = (
    "INSERT INTO prices (ticker, date, close, adj_close, volume, split_ratio, fetch_id) "
    "VALUES (?, ?, ?, ?, ?, ?, ?)"
)
YIELD = "INSERT INTO yields (series, date, value, fetch_id) VALUES (?, ?, ?, ?)"


def _fill_v5(conn):
    _add_fetches(conn, FETCHES)
    conn.executemany(PRICE, PRICES)
    conn.executemany(YIELD, YIELDS)
    conn.execute("INSERT INTO companies (cik, ticker, name) VALUES ('0000000123', 'TST', 'T')")
    conn.execute(
        "INSERT INTO ingest_runs (run_id, cik, companyfacts_sha256, concept_map_sha256, "
        "facts_kept, facts_new) VALUES (1, '0000000123', 'x', 'y', 0, 0)"
    )
    conn.execute(
        "INSERT INTO runs (run_id, cik, ticker, as_of, code_version, ingest_run_id, "
        "concept_map_sha256, price_fetch_sha256, index_fetch_sha256, yield_fetch_sha256, notes) "
        f"VALUES ('{RUN}', '0000000123', 'TST', '2020-09-01', 'c', 1, 'a', 'p1', 'i1', 'y1', 'n')"
    )
    conn.commit()


def _market_rows(conn):
    """The step-1 market rows by name, so a later migration that reorders columns still compares."""
    return (
        [
            tuple(r)
            for r in conn.execute(
                "SELECT ticker, date, close, adj_close, volume, split_ratio, fetch_id FROM prices "
                "WHERE fetch_id IN (1, 2) ORDER BY ticker, date"
            )
        ],
        [
            tuple(r)
            for r in conn.execute(
                "SELECT series, date, value, fetch_id FROM yields WHERE fetch_id = 3 "
                "ORDER BY series, date"
            )
        ],
    )


def _key(conn, table):
    """The primary key's columns in key order."""
    cols = [r for r in conn.execute(f"PRAGMA table_info({table})") if r["pk"]]
    return [r["name"] for r in sorted(cols, key=lambda r: r["pk"])]


def _point(p):
    """A price's or yield's day, value and download."""
    return (p.date, getattr(p, "close", getattr(p, "rate", None)), p.fetch_id)


def _keys_on(conn):
    return conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_0006_keeps_every_market_row_and_keys_it_by_its_download(db_path, tmp_path):
    with get_db_connection(db_path) as conn:
        assert apply_migrations(conn, migrations_upto(tmp_path, "upto5", lambda v: v <= 5))[-1] == 5
        _fill_v5(conn)
        # what 0006 is for: on v5 a newer download of the same day has nowhere to go
        _add_fetches(conn, NEW_FETCHES)
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            conn.execute(PRICE, ("TST", "2020-09-01", 134.5, 133.5, 1, None, 4))
        conn.rollback()
        assert _key(conn, "prices") == ["ticker", "date"]
        old_tables = tables(conn)
        old_schema = schema(conn)
        old_rows = {t: rows(conn, t) for t in old_tables}
        old_market = _market_rows(conn)
        assert old_rows["prices"] == sorted(PRICES, key=lambda r: (r[0], r[1]))
        assert len(old_rows["yields"]) == len(YIELDS)

    upto6 = migrations_upto(tmp_path, "upto6", lambda v: v <= 6)
    with get_db_connection(db_path) as conn:
        assert apply_migrations(conn, upto6) == [6]
        assert current_schema_version(conn) == 6
        assert _keys_on(conn)  # 0006 runs with foreign keys on and leaves them on
        assert tables(conn) == old_tables  # no table added or lost, no prices_new left
        for table in old_tables - {"schema_version"}:
            assert rows(conn, table) == old_rows[table], table
        assert _market_rows(conn) == old_market
        assert _key(conn, "prices") == ["ticker", "fetch_id", "date"]
        assert _key(conn, "yields") == ["series", "fetch_id", "date"]
        new_schema = schema(conn)
        for key, value in old_schema.items():  # only the two rebuilt tables changed text
            if value[0] not in {"schema_version", "prices", "yields"}:
                assert new_schema.get(key) == value, key
        assert {k for k in new_schema if new_schema[k][0] in {"prices", "yields"}} == {
            ("table", "prices"),
            ("table", "yields"),
            ("index", "sqlite_autoindex_prices_1"),  # the new key's index, renamed with its table
            ("index", "sqlite_autoindex_yields_1"),
        }
        for table in ("prices", "yields"):  # the rebuilt tables keep their rules
            sql = new_schema[("table", table)][1]
            assert "REFERENCES market_fetches (fetch_id)" in sql
        assert (
            "CHECK (split_ratio IS NULL OR split_ratio > 0)" in new_schema[("table", "prices")][1]
        )
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

        # the new key: a newer download of the same day is kept beside the old one
        _add_fetches(conn, NEW_FETCHES)
        conn.execute(PRICE, ("TST", "2020-09-01", 134.5, 133.5, 1, None, 4))
        conn.execute(PRICE, ("TST", "2020-09-02", 131.4, 130.4, 2, None, 4))
        conn.execute(YIELD, ("DGS10", "2020-09-01", 0.69, 5))
        conn.execute(YIELD, ("DGS10", "2020-09-02", 0.65, 5))
        conn.commit()
        assert _market_rows(conn) == old_market
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            conn.execute(PRICE, ("TST", "2020-09-01", 1.0, 1.0, 1, None, 4))
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            conn.execute(YIELD, ("DGS10", "2020-09-01", 1.0, 5))
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            conn.execute(PRICE, ("TST", "2020-09-03", 1.0, 1.0, 1, 0.0, 4))
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            conn.execute(PRICE, ("TST", "2020-09-03", 1.0, 1.0, 1, None, 99))
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            conn.execute(YIELD, ("DGS10", "2020-09-03", 1.0, 99))
        conn.rollback()

        assert apply_migrations(conn, upto6) == []  # already applied: nothing to do

    with get_db_connection(db_path) as conn:  # on to today's head
        assert apply_migrations(conn)
        assert current_schema_version(conn) == list_migrations()[-1][0]
        assert _keys_on(conn)
        assert _market_rows(conn) == old_market
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

        # Warren's readers see both downloads: the newest by default, the run's own when pinned
        day = date(2020, 9, 1)
        assert _point(raw_close(conn, "TST", day)) == (day, 134.5, 4)
        assert _point(risk_free_rate(conn, date(2020, 9, 2))) == (day, pytest.approx(0.0069), 5)
        with pin_fetches({("yahoo", "TST"): 1, ("fred", "DGS10"): 3}):
            assert _point(raw_close(conn, "TST", day)) == (day, 134.18, 1)
            assert _point(risk_free_rate(conn, date(2020, 9, 2))) == (day, pytest.approx(0.0068), 3)


@pytest.mark.parametrize(
    ("insert", "orphan"),
    [
        (PRICE, ("TST", "2020-09-02", 131.4, 130.4, 1, None, 99)),
        (YIELD, ("DGS10", "2020-09-02", 0.65, 99)),
    ],
    ids=["price", "yield"],
)
def test_0006_refuses_a_row_whose_download_does_not_exist(db_path, tmp_path, insert, orphan):
    """No real v5 file held one (the tables already had the foreign key), but a connection with
    foreign keys off could have written one: 0006 copies with them on, so it is refused and rolled
    back whole, never copied silently (backlog #831)."""
    with get_db_connection(db_path) as conn:
        assert apply_migrations(conn, migrations_upto(tmp_path, "upto5", lambda v: v <= 5))[-1] == 5
        _fill_v5(conn)
        conn.execute("PRAGMA foreign_keys=OFF;")
        conn.execute(insert, orphan)
        conn.commit()
        conn.execute("PRAGMA foreign_keys=ON;")
        assert len(conn.execute("PRAGMA foreign_key_check").fetchall()) == 1
        old_tables = tables(conn)
        old_schema = schema(conn)
        old_rows = {t: rows(conn, t) for t in old_tables}
        assert orphan in old_rows["prices"] + old_rows["yields"]

        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            apply_migrations(conn, migrations_upto(tmp_path, "upto6", lambda v: v <= 6))
        assert not conn.in_transaction
        assert _keys_on(conn)

    with get_db_connection(db_path) as conn:  # as it was: still v5, old key, every row
        assert current_schema_version(conn) == 5
        assert tables(conn) == old_tables  # no prices_new or yields_new left
        assert schema(conn) == old_schema
        assert _key(conn, "prices") == ["ticker", "date"]
        assert _key(conn, "yields") == ["series", "date"]
        for table in old_tables:
            assert rows(conn, table) == old_rows[table], table
