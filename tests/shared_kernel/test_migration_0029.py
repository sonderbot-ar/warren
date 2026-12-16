"""Migration 0029 (backlog #877): `news_files_gone`, a stale news file GDELT no longer serves."""

import sqlite3

import pytest

from shared_kernel.database import apply_migrations, current_schema_version
from tests.shared_kernel.migration_helpers import migrations_upto, rows, schema, versions_after

FILE = "INSERT INTO news_files VALUES (?, '2022-06-02T15:00:00Z', ?, ?, ?, ?, ?, 'a', 'f')"


def _v28(tmp_path):
    conn = sqlite3.connect(tmp_path / "w.db")
    conn.row_factory = sqlite3.Row
    apply_migrations(conn, migrations_upto(tmp_path, "older", lambda v: v <= 28))
    assert current_schema_version(conn) == 28
    for url, md5, status, total, kept, bad in [
        ("u_ok", "m1", "ok", 10, 1, 2),
        ("u_missing", None, "missing", None, None, None),
        ("u_zip", "m3", "bad_zip", None, None, None),
    ]:
        conn.execute(FILE, (url, md5, status, total, kept, bad))
    conn.commit()
    return conn


def test_0029_adds_one_table_and_changes_nothing_else(tmp_path):
    conn = _v28(tmp_path)
    before_schema, before_files = schema(conn), rows(conn, "news_files")
    assert apply_migrations(conn) == versions_after(28)
    assert rows(conn, "news_files") == before_files
    after = schema(conn)
    assert {k: v for k, v in after.items() if k in before_schema} == before_schema
    assert {k for k in after if k not in before_schema} == {
        ("table", "news_files_gone"),
        ("index", "sqlite_autoindex_news_files_gone_1"),  # its primary key
    }
    assert rows(conn, "news_files_gone") == []
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_a_gone_row_needs_its_file_and_is_one_per_alias_set(tmp_path):
    conn = _v28(tmp_path)
    apply_migrations(conn)
    conn.execute("PRAGMA foreign_keys = ON")
    add = "INSERT INTO news_files_gone (file_url, aliases_sha256, checked_at) VALUES (?, ?, 't')"
    conn.execute(add, ("u_ok", "b"))
    conn.execute(add, ("u_ok", "c"))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(add, ("u_ok", "b"))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(add, ("u_nowhere", "b"))
