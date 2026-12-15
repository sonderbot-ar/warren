"""Migration 0028 (backlog #879): `bad_zip`, a news file that passes its MD5 but won't unpack."""

import sqlite3

import pytest

from shared_kernel.database import apply_migrations, current_schema_version
from tests.shared_kernel.migration_helpers import migrations_upto, rows, schema, versions_after

FILE = "INSERT INTO news_files VALUES (?, '2022-06-02T15:00:00Z', ?, ?, ?, ?, ?, 'a', 'f')"


def _v27(tmp_path):
    conn = sqlite3.connect(tmp_path / "w.db")
    conn.row_factory = sqlite3.Row
    apply_migrations(conn, migrations_upto(tmp_path, "older", lambda v: v <= 27))
    assert current_schema_version(conn) == 27
    for url, md5, status, total, kept, bad in [
        ("u_ok", "m1", "ok", 10, 1, 2),
        ("u_missing", None, "missing", None, None, None),
        ("u_fetch", "m3", "fetch_error", None, None, None),
        ("u_md5", "m4", "bad_md5", None, None, None),
    ]:
        conn.execute(FILE, (url, md5, status, total, kept, bad))
    conn.execute("INSERT INTO articles (article_id, url, source) VALUES ('a1', 'https://a', 'a')")
    conn.execute(
        "INSERT INTO article_sightings (article_id, file_url, seen_at, title, title_from_url, "
        "tone, themes_json, orgs_json) VALUES ('a1', 'u_ok', 't', 'x', 0, 1.0, '[]', '[]')"
    )
    conn.commit()
    return conn


def test_0028_keeps_every_news_file_and_sighting(tmp_path):
    conn = _v27(tmp_path)
    before_files, before_sightings = rows(conn, "news_files"), rows(conn, "article_sightings")
    others = {k: v for k, v in schema(conn).items() if v[0] != "news_files"}
    assert apply_migrations(conn) == versions_after(27)
    assert rows(conn, "news_files") == before_files
    assert rows(conn, "article_sightings") == before_sightings
    # every other table and index is left as it was; 0028 only rebuilds news_files
    assert {k: v for k, v in schema(conn).items() if k in others} == others
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_bad_zip_is_refused_before_0028_and_accepted_after(tmp_path):
    conn = _v27(tmp_path)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(FILE, ("u_zip", "m5", "bad_zip", None, None, None))
    conn.rollback()
    apply_migrations(conn)
    conn.execute(FILE, ("u_zip", "m5", "bad_zip", None, None, None))
    with pytest.raises(sqlite3.IntegrityError):  # any other status is still refused
        conn.execute(FILE, ("u_other", "m6", "broken", None, None, None))
