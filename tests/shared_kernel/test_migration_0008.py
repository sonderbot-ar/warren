"""0008 adds the Monte Carlo tables to a database that already holds runs, and leaves those runs
as they were (backlog #34, from the gatekeeper's review of PR #30)."""

import shutil
import sqlite3

import pytest

from shared_kernel.database import (
    MIGRATIONS_DIR,
    apply_migrations,
    current_schema_version,
    get_db_connection,
    list_migrations,
)

RUN = "TST_2020-06-30_1"
NEW_TABLES = {"shocks", "simulations", "simulation_shocks", "simulation_outputs"}


def _dir(tmp_path, name, keep):
    folder = tmp_path / name
    folder.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if keep(int(path.name[:4])):
            shutil.copy(path, folder / path.name)
    return folder


def _fill_v7(conn):
    conn.execute("INSERT INTO companies (cik, ticker, name) VALUES ('0000000123', 'TST', 'T')")
    conn.execute(
        "INSERT INTO ingest_runs (run_id, cik, companyfacts_sha256, concept_map_sha256, "
        "facts_kept, facts_new) VALUES (1, '0000000123', 'x', 'y', 0, 0)"
    )
    conn.execute(
        "INSERT INTO runs (run_id, cik, ticker, as_of, code_version, ingest_run_id, "
        "concept_map_sha256, price_fetch_sha256, index_fetch_sha256, yield_fetch_sha256, notes) "
        f"VALUES ('{RUN}', '0000000123', 'TST', '2020-06-30', 'c', 1, 'a', 'b', 'c', 'd', 'n')"
    )
    conn.executemany(
        "INSERT INTO assumptions (run_id, name, period, value, source, method) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [
            (RUN, "revenue_growth", "FY2020Q3", 0.0123456789, "computed", "trailing"),
            (RUN, "erp_method", "-", None, "user", "historical"),  # a choice: no value
        ],
    )
    conn.executemany(
        "INSERT INTO run_outputs (run_id, name, period, value) VALUES (?, ?, ?, ?)",
        [(RUN, "revenue", "FY2020Q3", 1234.5678), (RUN, "value_per_share", "-", 98.765)],
    )
    conn.execute(
        "INSERT INTO eval_cases (case_id, ticker, cik, event_date, event_type, description, "
        "horizon_quarters, selected_because) VALUES ('TST_2020-07-01', 'TST', '0000000123', "
        "'2020-07-01', 'earnings', 'd', 2, 's')"
    )
    conn.execute(
        "INSERT INTO eval_batches (batch_id, code_version, cases_sha256) VALUES ('b1', 'c', 'h')"
    )
    conn.execute(
        "INSERT INTO eval_results (batch_id, case_id, run_id, variant, item, period, horizon, "
        "forecast, actual, error, status) VALUES ('b1', 'TST_2020-07-01', ?, 'baseline', "
        "'revenue', 'FY2020Q3', 1, 1234.5678, 1200.0, 0.0288, 'ok')",
        (RUN,),
    )
    conn.commit()


def _tables(conn):
    return {
        r["name"]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    }


def _schema(conn):
    """Every table's and index's stored text; SQLite's automatic indexes have none, so by name."""
    rows = conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_master").fetchall()
    return {(r["type"], r["name"]): (r["tbl_name"], r["sql"]) for r in rows}


def _rows(conn, table):
    n = len(conn.execute(f"PRAGMA table_info({table})").fetchall())
    order = ", ".join(str(i) for i in range(1, n + 1))
    return [tuple(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY {order}")]


def _run_rows(conn):
    """The step-1 rows, read by key, so later migrations that rebuild a table still compare."""
    return (
        tuple(
            conn.execute(
                "SELECT run_id, cik, ticker, as_of, created_at, seed, code_version, ingest_run_id, "
                "concept_map_sha256, price_fetch_sha256, index_fetch_sha256, yield_fetch_sha256, "
                "notes FROM runs WHERE run_id = ?",
                (RUN,),
            ).fetchone()
        ),
        [
            tuple(r)
            for r in conn.execute(
                "SELECT name, period, value, source, method FROM assumptions WHERE run_id = ? "
                "ORDER BY name, period",
                (RUN,),
            )
        ],
        [
            tuple(r)
            for r in conn.execute(
                "SELECT name, period, value FROM run_outputs WHERE run_id = ? "
                "ORDER BY name, period",
                (RUN,),
            )
        ],
        [
            tuple(r)
            for r in conn.execute(
                "SELECT batch_id, case_id, variant, item, period, horizon, forecast, actual, "
                "error, status FROM eval_results WHERE run_id = ?",
                (RUN,),
            )
        ],
    )


SHOCK = (
    "INSERT INTO shocks (shock_id, run_id, driver, low, base, high, start_period, horizon, decay, "
    "source, rationale) VALUES (?, ?, 'revenue_growth', ?, ?, ?, 1, 4, 0.5, 'user', 'r')"
)


def test_0008_adds_empty_monte_carlo_tables_and_leaves_stored_runs_as_they_were(db_path, tmp_path):
    with get_db_connection(db_path) as conn:
        assert apply_migrations(conn, _dir(tmp_path, "upto7", lambda v: v <= 7))[-1] == 7
        _fill_v7(conn)
        old_tables = _tables(conn)
        old_schema = _schema(conn)
        old_rows = {t: _rows(conn, t) for t in old_tables}
        old_run = _run_rows(conn)
        assert not old_tables & NEW_TABLES

    upto8 = _dir(tmp_path, "upto8", lambda v: v <= 8)
    with get_db_connection(db_path) as conn:
        assert apply_migrations(conn, upto8) == [8]
        assert current_schema_version(conn) == 8
        assert _tables(conn) - old_tables == NEW_TABLES
        schema = _schema(conn)
        for key, value in old_schema.items():
            if key != ("table", "schema_version"):
                assert schema[key] == value, key
        for key in schema.keys() - old_schema.keys():  # no new index or trigger on an old table
            assert schema[key][0] in NEW_TABLES, key
        for table in old_tables - {"schema_version"}:
            assert _rows(conn, table) == old_rows[table], table
        for table in NEW_TABLES:
            assert _rows(conn, table) == [], table
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

        # the new tables take a shock and a simulation on the stored run
        conn.execute(SHOCK, ("s1", RUN, -6.0, -2.0, -1.0))
        conn.execute(
            "INSERT INTO simulations (sim_id, run_id, seed, n_samples, code_version, "
            f"shocks_sha256, currency) VALUES ('{RUN}_sim1', '{RUN}', 5, 500, 'c', 'h', 'USD')"
        )
        conn.execute(
            f"INSERT INTO simulation_shocks (sim_id, shock_id, position) VALUES ('{RUN}_sim1', "
            "'s1', 0)"
        )
        conn.execute(
            "INSERT INTO simulation_outputs (sim_id, name, period, baseline, p10, p50, p90, mean) "
            f"VALUES ('{RUN}_sim1', 'value_per_share', '-', 98.765, 90, 98, 105, 97.9)"
        )
        conn.commit()
        row = conn.execute(
            "SELECT s.run_id, k.position, o.p50 FROM simulations s JOIN simulation_shocks k "
            "USING (sim_id) JOIN simulation_outputs o USING (sim_id)"
        ).fetchone()
        assert tuple(row) == (RUN, 0, 98)
        assert _run_rows(conn) == old_run

        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            conn.execute(SHOCK, ("s2", "NO_SUCH_RUN", -6.0, -2.0, -1.0))
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            conn.execute(SHOCK, ("s3", RUN, -1.0, -2.0, 0.0))  # p10 above p50
        conn.rollback()

        assert apply_migrations(conn, upto8) == []  # already applied: nothing to do

    with get_db_connection(db_path) as conn:  # on to today's head
        assert apply_migrations(conn)
        assert current_schema_version(conn) == list_migrations()[-1][0]
        assert _run_rows(conn) == old_run
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
