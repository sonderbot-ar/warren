"""Migration 0024 (backlog #472): the revenue-parts tables on an existing database."""

import sqlite3

import pytest

from shared_kernel.database import MIGRATIONS_DIR, apply_migrations, current_schema_version
from tests.shared_kernel.migration_helpers import versions_after


def test_0024_applies_to_a_version_23_database(tmp_path):
    conn = sqlite3.connect(tmp_path / "w.db")
    older = tmp_path / "older"
    older.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if int(path.name[:4]) <= 23:
            (older / path.name).write_text(path.read_text())
    apply_migrations(conn, older)
    assert current_schema_version(conn) == 23
    assert apply_migrations(conn) == versions_after(23)
    conn.execute("INSERT INTO revenue_part_files VALUES ('f', 'u', 's', 1, 't', 0)")
    row = ("0000320193", "a", "10-K", "2019-10-31", "us-gaap:Revenues", "2019-09-30", 4)
    conn.execute("INSERT INTO revenue_part_facts VALUES (?,?,?,?,?,?,?,'',0,1.0,-6,'f')", row)
    with pytest.raises(sqlite3.IntegrityError):  # the plain total is '' and collides
        conn.execute("INSERT INTO revenue_part_facts VALUES (?,?,?,?,?,?,?,'',0,2.0,-6,'f')", row)
    with pytest.raises(sqlite3.IntegrityError):  # a half year is not stored
        conn.execute(
            "INSERT INTO revenue_part_facts VALUES (?,?,?,?,?,?,2,'X=Y;',1,1.0,-6,'f')", row[:6]
        )
