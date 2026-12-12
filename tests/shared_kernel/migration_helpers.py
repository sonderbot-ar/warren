"""Helpers shared by the migration tests (backlog #831): a folder of migrations up to a version,
and a database's tables, stored schema text and rows, for before-and-after comparisons."""

import shutil

from shared_kernel.database import MIGRATIONS_DIR


def migrations_upto(tmp_path, name, keep):
    """A new folder `name` under `tmp_path` holding a copy of each migration whose version `keep`
    accepts."""
    folder = tmp_path / name
    folder.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if keep(int(path.name[:4])):
            shutil.copy(path, folder / path.name)
    return folder


def tables(conn):
    return {
        r["name"]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    }


def schema(conn):
    """Every table's and index's stored text; SQLite's automatic indexes have none, so by name."""
    rows = conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_master").fetchall()
    return {(r["type"], r["name"]): (r["tbl_name"], r["sql"]) for r in rows}


def rows(conn, table):
    """Every row of `table`, all columns, sorted by every column."""
    n = len(conn.execute(f"PRAGMA table_info({table})").fetchall())
    order = ", ".join(str(i) for i in range(1, n + 1))
    return [tuple(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY {order}")]
