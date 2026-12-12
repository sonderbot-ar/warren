"""Migration 0025 (backlog #680 item 4): counts of revenue rows with unknown axes."""

import sqlite3

import pytest

from shared_kernel.database import MIGRATIONS_DIR, apply_migrations, current_schema_version
from tests.shared_kernel.migration_helpers import versions_after


def test_0025_applies_to_a_version_24_database(tmp_path):
    conn = sqlite3.connect(tmp_path / "w.db")
    older = tmp_path / "older"
    older.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if int(path.name[:4]) <= 24:
            (older / path.name).write_text(path.read_text())
    apply_migrations(conn, older)
    assert current_schema_version(conn) == 24
    conn.execute("INSERT INTO revenue_part_files VALUES ('f', 'u', 's', 1, 't', 0)")
    assert apply_migrations(conn) == versions_after(24)
    row = ("f", "0000320193", "a", "2019-10-31", "2019-09-30", 4)
    conn.execute("INSERT INTO revenue_part_skips VALUES (?,?,?,?,?,?,'unknown_dimensions',2)", row)
    with pytest.raises(sqlite3.IntegrityError):  # one count per file, filing, period, reason
        conn.execute(
            "INSERT INTO revenue_part_skips VALUES (?,?,?,?,?,?,'unknown_dimensions',3)", row
        )
    with pytest.raises(sqlite3.IntegrityError):  # an unknown reason
        conn.execute("INSERT INTO revenue_part_skips VALUES (?,?,?,?,?,?,'other',1)", row)
    with pytest.raises(sqlite3.IntegrityError):  # a zero count is not stored
        conn.execute(
            "INSERT INTO revenue_part_skips VALUES ('f','c','b','d','e',1,'unknown_dimensions',0)"
        )
