"""Migration 0009, aliases, company matching and ingestion with a manifest (M5 Step 2)."""

import hashlib
import io
import json
import shutil
import sqlite3
import zipfile
from datetime import UTC, date, datetime, timedelta

import pytest

from domains.news import matching, store
from domains.news.gdelt import ArticleRecord, MasterEntry
from domains.news.matching import AliasError, normalise
from shared_kernel.database import MIGRATIONS_DIR, apply_migrations, get_db_connection
from tests.news.conftest import COMPANIES
from tests.shared_kernel.migration_helpers import versions_after

AAPL, MSFT, WMT, KO = "0000320193", "0000789019", "0000104169", "0000021344"
NOW = datetime(2026, 10, 30, tzinfo=UTC)
T0 = datetime(2022, 6, 2, 15, tzinfo=UTC)


@pytest.fixture
def aliases(conn):
    return matching.load_aliases(conn)


def record(url="https://www.reuters.com/a", orgs=("microsoft corp",), title="x", ts=T0, file="f1"):
    return ArticleRecord(url, "reuters.com", ts, title, False, -1.0, ("ECON_CURRENCY",), orgs, file)


def gkg_line(url, orgs, title, ts="20220602150000") -> str:
    cols = [""] * 27
    cols[1], cols[3], cols[4] = ts, "reuters.com", url
    cols[14] = ";".join(f"{o},1" for o in orgs)
    cols[15] = "-1.0,1,2,3,4,5,6"
    cols[26] = f"<PAGE_TITLE>{title}</PAGE_TITLE>"
    return "\t".join(cols)


def gkg_file(url: str, lines: list[str]) -> tuple[MasterEntry, bytes]:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("f.gkg.csv", "\n".join(lines) + "\n")
    content = buffer.getvalue()
    return MasterEntry(url, len(content), hashlib.md5(content).hexdigest()), content  # noqa: S324


URL1 = "http://data.gdeltproject.org/gdeltv2/20220602150000.gkg.csv.zip"
URL2 = "http://data.gdeltproject.org/gdeltv2/20220602151500.gkg.csv.zip"
URL_STEP = timedelta(minutes=15)


def test_migration_0009_applies_to_an_existing_database(tmp_path, db_path):
    older = tmp_path / "older"
    older.mkdir()
    for path in MIGRATIONS_DIR.glob("000[1-8]_*.sql"):
        shutil.copy(path, older / path.name)
    with get_db_connection(db_path) as conn:
        apply_migrations(conn, older)
        conn.execute("INSERT INTO companies (cik, ticker, name) VALUES ('0000000001', 'TST', 'T')")
        conn.commit()
        assert apply_migrations(conn) == versions_after(8)
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"news_files", "articles", "article_sightings", "events", "sightings_fts"} <= tables
        assert conn.execute("SELECT ticker FROM companies").fetchone()[0] == "TST"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("PROCTER & GAMBLE Co", "procter and gamble"),
        ("P&G", "p and g"),
        ("The Coca-Cola Company", "coca cola"),
        ("JOHNSON & JOHNSON ET AL", "johnson and johnson"),
        ("Wal-Mart Stores, Inc.", "wal mart stores"),
    ],
)
def test_normalise(text, expected):
    assert normalise(text) == expected


def test_aliases_come_from_edgar_and_the_file_and_short_ones_are_refused(conn, aliases, tmp_path):
    names = {(a.cik, a.alias, a.kind) for a in aliases.aliases}
    assert (MSFT, "microsoft", "include") in names  # aliases.csv
    assert (WMT, "wal mart stores", "include") in names  # EDGAR's former name
    bad = tmp_path / "aliases.csv"
    bad.write_text("ticker,alias,kind,from,note\nPG,P&G Co,include,,\n")
    assert matching.load_aliases(conn, bad)  # `p and g` is long enough
    bad.write_text("ticker,alias,kind,from,note\nPG,PG,include,,\n")
    with pytest.raises(AliasError, match="too short"):
        matching.load_aliases(conn, bad)


def test_an_excluded_name_is_not_the_company(aliases):
    day = date(2021, 6, 23)
    assert matching.match(("apple daily",), "Apple Daily shuts down", day, aliases) == {}
    assert matching.match((), "Apple sues Apple Daily", date(2021, 6, 23), aliases) == {
        AAPL: "title_alias"
    }


def test_a_bottler_is_not_coca_cola_but_a_story_mentioning_one_still_is(aliases):
    day = date(2022, 6, 2)
    assert matching.match(("coca cola femsa",), None, day, aliases) == {}
    both = matching.match(("coca cola femsa", "the coca-cola company"), None, day, aliases)
    assert both == {KO: "org_exact"}


def test_a_subsidiary_counts_only_from_its_date(aliases):
    assert matching.match(("activision blizzard",), None, date(2023, 1, 18), aliases) == {}
    assert matching.match(("activision blizzard",), None, date(2023, 10, 13), aliases) == {
        MSFT: "org_subsidiary"
    }
    assert matching.match(("walmex",), None, date(2019, 1, 1), aliases) == {WMT: "org_subsidiary"}


def test_one_article_two_companies_and_the_strongest_method_wins(aliases):
    found = matching.match(
        ("microsoft",), "Walmart and Microsoft team up", date(2022, 6, 2), aliases
    )
    assert found == {MSFT: "org_exact", WMT: "title_alias"}


def test_url_normalisation_drops_scheme_www_tracking_and_fragment():
    a = "https://www.example.com/story?id=7&utm_source=x&fbclid=y#top"
    assert store.normalise_url(a) == "example.com/story?id=7"
    assert store.article_id(a) == store.article_id("http://example.com/story?id=7")


def test_only_matched_rows_are_kept_and_reingesting_adds_nothing(conn, aliases):
    entry, content = gkg_file(URL1, [
        gkg_line("https://a.com/1", ["microsoft corp"], "Microsoft cuts forecast"),
        gkg_line("https://a.com/2", ["federal reserve"], "Fed raises rates"),
    ])  # fmt: skip
    result = store.ingest_file(conn, entry, aliases, lambda _: content, lambda: NOW)
    assert (result.status, result.rows_total, result.rows_kept) == ("ok", 2, 1)
    again = store.ingest_file(conn, entry, aliases, lambda _: pytest.fail("fetched twice"))
    assert again.status == "skipped"
    assert conn.execute("SELECT COUNT(*) FROM article_sightings").fetchone()[0] == 1


def test_every_company_is_matched_whatever_window_asked(conn, aliases):
    entry, content = gkg_file(URL1, [
        gkg_line("https://a.com/1", ["microsoft"], "Microsoft news"),
        gkg_line("https://a.com/2", ["exxon mobil"], "Exxon news"),
    ])  # fmt: skip
    store.ingest_file(conn, entry, aliases, lambda _: content, lambda: NOW)
    ciks = {r[0] for r in conn.execute("SELECT cik FROM article_companies")}
    assert ciks == {MSFT, "0000034088"}


def test_a_url_seen_in_two_files_keeps_both_sightings(conn, aliases):
    for url, title in ((URL1, "First title"), (URL2, "Microsoft: later title")):
        entry, content = gkg_file(url, [gkg_line("https://a.com/1", ["microsoft"], title)])
        store.ingest_file(conn, entry, aliases, lambda _, c=content: c, lambda: NOW)
    titles = [r[0] for r in conn.execute("SELECT title FROM article_sightings ORDER BY file_url")]
    assert titles == ["First title", "Microsoft: later title"]
    assert conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 1


def test_a_bad_md5_and_a_missing_file_are_recorded(conn, aliases):
    entry, content = gkg_file(URL1, [gkg_line("https://a.com/1", ["microsoft"], "t")])
    wrong = MasterEntry(entry.url, entry.size, "0" * 32)
    assert (
        store.ingest_file(conn, wrong, aliases, lambda _: content, lambda: NOW).status == "bad_md5"
    )
    slot = datetime(2022, 6, 2, 15, 30, tzinfo=UTC)
    assert store.record_missing_slot(conn, slot, aliases, NOW).status == "missing"
    rows = dict(conn.execute("SELECT file_url, status FROM news_files").fetchall())
    assert rows[URL1] == "bad_md5"
    assert rows["http://data.gdeltproject.org/gdeltv2/20220602153000.gkg.csv.zip"] == "missing"
    assert conn.execute("SELECT COUNT(*) FROM article_sightings").fetchone()[0] == 0


def test_a_changed_alias_set_reads_the_file_again_and_replaces_its_matches(conn, aliases, tmp_path):
    entry, content = gkg_file(URL1, [gkg_line("https://a.com/1", ["contoso"], "Contoso news")])
    store.ingest_file(conn, entry, aliases, lambda _: content, lambda: NOW)
    assert conn.execute("SELECT COUNT(*) FROM article_companies").fetchone()[0] == 0
    extra = tmp_path / "aliases.csv"
    extra.write_text(
        matching.ALIASES_PATH.read_text() + "MSFT,contoso,subsidiary,,a made-up unit\n"
    )
    wider = matching.load_aliases(conn, extra)
    assert wider.sha256 != aliases.sha256
    assert store.stale_files(conn, wider) == [URL1]
    store.ingest_file(conn, entry, wider, lambda _: content, lambda: NOW)
    assert [tuple(r) for r in conn.execute("SELECT cik, method FROM article_companies")] == [
        (MSFT, "org_subsidiary")
    ]
    assert store.stale_files(conn, wider) == []


def test_search_index_follows_sightings(conn, aliases):
    entry, content = gkg_file(URL1, [gkg_line("https://a.com/1", ["microsoft"], "Currency hit")])
    store.ingest_file(conn, entry, aliases, lambda _: content, lambda: NOW)
    hits = conn.execute("SELECT title FROM sightings_fts WHERE sightings_fts MATCH 'currency'")
    assert [r[0] for r in hits] == ["Currency hit"]


def test_a_file_read_before_keeps_its_rows_when_it_cant_be_fetched_again(conn, aliases, tmp_path):
    import requests

    entry, content = gkg_file(URL1, [gkg_line("https://a.com/1", ["microsoft"], "t")])
    store.ingest_file(conn, entry, aliases, lambda _: content, lambda: NOW)
    extra = tmp_path / "aliases.csv"
    extra.write_text(matching.ALIASES_PATH.read_text() + "MSFT,contoso,subsidiary,,made up\n")
    wider = matching.load_aliases(conn, extra)

    def down(_):
        raise requests.ConnectionError("offline")

    assert store.ingest_file(conn, entry, wider, down, lambda: NOW).status == "fetch_error"
    assert conn.execute("SELECT COUNT(*) FROM article_sightings").fetchone()[0] == 1
    assert store.stale_files(conn, wider) == [URL1]  # still to be read again


def _read_then_widen(conn, aliases, tmp_path):
    """An `ok` file with one sighting, and a wider alias set that makes it stale."""
    entry, content = gkg_file(URL1, [gkg_line("https://a.com/1", ["microsoft"], "t")])
    store.ingest_file(conn, entry, aliases, lambda _: content, lambda: NOW)
    extra = tmp_path / "aliases.csv"
    extra.write_text(matching.ALIASES_PATH.read_text() + "MSFT,contoso,subsidiary,,made up\n")
    return entry, content, matching.load_aliases(conn, extra)


def _file_state(conn):
    row = conn.execute("SELECT * FROM news_files WHERE file_url = ?", (URL1,)).fetchone()
    sightings = conn.execute("SELECT * FROM article_sightings ORDER BY article_id").fetchall()
    matches = conn.execute("SELECT * FROM article_companies ORDER BY article_id, cik").fetchall()
    return tuple(row), [tuple(r) for r in sightings], [tuple(r) for r in matches]


def test_a_corrupt_re_download_keeps_a_file_already_read(conn, aliases, tmp_path):
    # backlog #876: the old code cleared the rows, then recorded bad_md5 with a new stamp
    entry, content, wider = _read_then_widen(conn, aliases, tmp_path)
    before = _file_state(conn)
    later = NOW + timedelta(days=30)
    result = store.ingest_file(conn, entry, wider, lambda _: content + b"x", lambda: later)
    assert result.status == "bad_md5"
    assert _file_state(conn) == before  # status, alias set, stamp, counts, sightings, matches
    assert len(before[1]) == 1
    assert store.stale_files(conn, wider) == [URL1]  # still to be read again


def test_a_stale_file_kept_after_a_corrupt_download_is_read_on_the_next_good_one(
    conn, aliases, tmp_path
):
    entry, _, wider = _read_then_widen(conn, aliases, tmp_path)
    store.ingest_file(conn, entry, wider, lambda _: b"corrupt", lambda: NOW)
    lines = [
        gkg_line("https://a.com/1", ["microsoft"], "t"),
        gkg_line("https://a.com/2", ["contoso"], "u"),
    ]
    good, content = gkg_file(URL1, lines)
    later = NOW + timedelta(days=1)
    result = store.ingest_file(conn, good, wider, lambda _: content, lambda: later)
    assert (result.status, result.rows_kept) == ("ok", 2)
    assert store.stale_files(conn, wider) == []
    row = conn.execute("SELECT aliases_sha256, fetched_at FROM news_files").fetchone()
    assert tuple(row) == (wider.sha256, store.iso(later))


def test_a_corrupt_first_download_is_still_recorded_bad_md5(conn, aliases):
    entry, content = gkg_file(URL1, [gkg_line("https://a.com/1", ["microsoft"], "t")])
    result = store.ingest_file(conn, entry, aliases, lambda _: content + b"x", lambda: NOW)
    assert result.status == "bad_md5"
    row = conn.execute("SELECT status, fetched_at FROM news_files").fetchone()
    assert tuple(row) == ("bad_md5", store.iso(NOW))


def _two_file_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("a.gkg.csv", "")
        archive.writestr("b.gkg.csv", "")
    return buffer.getvalue()


UNPACKABLE = {"not a zip": b"not a zip", "two files": _two_file_zip()}


def _broken(url: str, content: bytes) -> MasterEntry:
    return MasterEntry(url, len(content), hashlib.md5(content).hexdigest())  # noqa: S324


@pytest.mark.parametrize("content", UNPACKABLE.values(), ids=UNPACKABLE.keys())
def test_a_file_that_passes_its_md5_but_wont_unpack_is_bad_zip_and_keeps_the_rows(
    conn, aliases, tmp_path, content
):
    # backlog #879 reverses #876's "raise": GDELT's own broken file is a recorded status, and a
    # file read fine before still keeps everything it had (the same `rematch` path)
    entry, _, wider = _read_then_widen(conn, aliases, tmp_path)
    before = _file_state(conn)
    later = NOW + timedelta(days=30)
    result = store.ingest_file(
        conn, _broken(URL1, content), wider, lambda _: content, lambda: later
    )
    assert result.status == "bad_zip"
    assert _file_state(conn) == before  # status, alias set, stamp, counts, sightings, matches
    assert store.stale_files(conn, wider) == [URL1]  # still to be read again


def test_a_first_download_that_wont_unpack_is_recorded_bad_zip_with_its_stamp(conn, aliases):
    content = b"not a zip"
    result = store.ingest_file(
        conn, _broken(URL1, content), aliases, lambda _: content, lambda: NOW
    )
    assert (result.status, result.rows_total, result.rows_kept) == ("bad_zip", 0, 0)
    row = conn.execute("SELECT status, fetched_at, rows_total FROM news_files").fetchone()
    assert tuple(row) == ("bad_zip", store.iso(NOW), None)
    assert conn.execute("SELECT COUNT(*) FROM article_sightings").fetchone()[0] == 0
    # it is read again on the next run, like bad_md5: GDELT may publish the file again
    assert store._needs_read(store._file_row(conn, URL1), aliases)


def test_a_window_with_a_file_that_wont_unpack_reads_every_other_file(conn, aliases):
    # on main the broken middle file raised and stopped the window: the third was never read
    entries, contents = {}, {}
    for i in range(3):
        ts = T0 + i * URL_STEP
        url = f"http://data.gdeltproject.org/gdeltv2/{ts:%Y%m%d%H%M%S}.gkg.csv.zip"
        entry, content = gkg_file(url, [gkg_line(f"https://a.com/{i}", ["microsoft"], f"t{i}")])
        if i == 1:
            content = _two_file_zip()
            entry = _broken(url, content)
        entries[ts], contents[url] = entry, content
    start, end = T0, T0 + 3 * URL_STEP
    results = store.ingest_window(
        conn, entries, start, end, aliases, lambda u: contents[u], lambda: NOW, 2
    )
    assert [r.status for r in results] == ["ok", "bad_zip", "ok"]
    rows = conn.execute("SELECT status FROM news_files ORDER BY file_ts").fetchall()
    assert [r[0] for r in rows] == ["ok", "bad_zip", "ok"]
    assert conn.execute("SELECT COUNT(*) FROM article_sightings").fetchone()[0] == 2


def test_a_title_made_from_the_url_is_kept_but_doesnt_match_a_company(conn, aliases):
    line = gkg_line("https://a.com/news/microsoft-cuts-revenue-forecast-12345.html", [], "")
    line = line.rsplit("\t", 1)[0] + "\t"  # no PAGE_TITLE, as in GDELT files before oct.2019
    matched = gkg_line("https://a.com/news/microsoft-opens-data-centre", ["microsoft"], "")
    entry, content = gkg_file(URL1, [line, matched.rsplit("\t", 1)[0] + "\t"])
    store.ingest_file(conn, entry, aliases, lambda _: content, lambda: NOW)
    rows = conn.execute("SELECT title, title_from_url FROM article_sightings").fetchall()
    # the first has Microsoft only in its URL words: not matched; the second by organisation
    assert [tuple(r) for r in rows] == [("microsoft opens data centre", 1)]


def test_a_window_downloads_in_parallel_skips_files_read_before_and_keeps_file_order(conn, aliases):
    entries, contents = {}, {}
    for i in range(10):
        ts = datetime(2022, 6, 2, 15, tzinfo=UTC) + i * (URL_STEP)
        url = f"http://data.gdeltproject.org/gdeltv2/{ts:%Y%m%d%H%M%S}.gkg.csv.zip"
        entry, content = gkg_file(url, [gkg_line(f"https://a.com/{i}", ["microsoft"], f"t{i}")])
        entries[ts], contents[url] = entry, content
    first = sorted(entries)[:3]
    for ts in first:
        store.ingest_file(conn, entries[ts], aliases, lambda u: contents[u], lambda: NOW)
    fetched = []

    def download(url):
        fetched.append(url)
        return contents[url]

    start, end = min(entries), max(entries) + URL_STEP
    results = store.ingest_window(conn, entries, start, end, aliases, download, lambda: NOW, 4)
    assert [r.file_url for r in results] == [entries[ts].url for ts in sorted(entries)]
    assert [r.status for r in results] == ["skipped"] * 3 + ["ok"] * 7
    assert sorted(fetched) == sorted(entries[ts].url for ts in sorted(entries)[3:])
    assert conn.execute("SELECT COUNT(*) FROM article_sightings").fetchone()[0] == 10


def test_a_file_gone_from_the_server_is_missing_and_a_download_error_is_a_fetch_error(
    conn, aliases
):
    import requests

    from domains.news.gdelt import FileGone

    entry, content = gkg_file(URL1, [gkg_line("https://a.com/1", ["microsoft"], "t")])
    other, _ = gkg_file(URL2, [gkg_line("https://a.com/2", ["microsoft"], "t")])

    def gone(_):
        raise FileGone("404")

    def offline(_):
        raise requests.ConnectionError("offline")

    assert store.ingest_file(conn, entry, aliases, gone, lambda: NOW).status == "missing"
    assert store.ingest_file(conn, other, aliases, offline, lambda: NOW).status == "fetch_error"
    rows = dict(conn.execute("SELECT file_url, status FROM news_files").fetchall())
    assert rows == {URL1: "missing", URL2: "fetch_error"}
    # the next run reads the failed file again
    result = store.ingest_file(conn, entry, aliases, lambda _: content, lambda: NOW)
    assert (result.status, result.rows_kept) == ("ok", 1)


def test_migration_0011_keeps_news_rows_and_accepts_fetch_error(tmp_path, db_path):
    older = tmp_path / "older"
    older.mkdir()
    for path in MIGRATIONS_DIR.glob("00[01][0-9]_*.sql"):
        if path.name < "0011":
            shutil.copy(path, older / path.name)
    entry, content = gkg_file(URL1, [gkg_line("https://a.com/1", ["microsoft"], "t")])
    with get_db_connection(db_path) as conn:
        apply_migrations(conn, older)
        for cik, ticker, names in COMPANIES:
            conn.execute(
                "INSERT INTO companies (cik, ticker, name, aliases_json) VALUES (?, ?, ?, ?)",
                (cik, ticker, names[0], json.dumps(names)),
            )
        conn.commit()
        aliases = matching.load_aliases(conn)
        store.ingest_file(conn, entry, aliases, lambda _: content, lambda: NOW)
        store.record_missing_slot(conn, T0 + URL_STEP, aliases, NOW)
        before = conn.execute("SELECT * FROM news_files ORDER BY file_url").fetchall()
        assert apply_migrations(conn) == versions_after(10)
        assert conn.execute("SELECT * FROM news_files ORDER BY file_url").fetchall() == before
        assert conn.execute("SELECT COUNT(*) FROM article_sightings").fetchone()[0] == 1
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        conn.execute("UPDATE news_files SET status = 'fetch_error' WHERE file_url = ?", (URL1,))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE news_files SET status = 'lost' WHERE file_url = ?", (URL1,))


def test_a_slow_file_doesnt_stop_the_next_downloads_from_starting(conn, aliases):
    import threading

    entries, contents = {}, {}
    for i in range(8):
        ts = T0 + i * URL_STEP
        url = f"http://data.gdeltproject.org/gdeltv2/{ts:%Y%m%d%H%M%S}.gkg.csv.zip"
        entry, content = gkg_file(url, [gkg_line(f"https://a.com/{i}", ["microsoft"], f"t{i}")])
        entries[ts], contents[url] = entry, content
    urls = [entries[ts].url for ts in sorted(entries)]
    slow, fourth = urls[1], urls[3]
    release, lock = threading.Event(), threading.Lock()
    active, peak = [0], [0]

    def download(url):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        if url == fourth:  # starts only once the first file is stored, while the second is slow
            release.set()
        if url == slow:
            assert release.wait(5), "the window waited for its slowest file"
        with lock:
            active[0] -= 1
        return contents[url]

    # with three workers, chunked downloads would start the fourth file only after the slow one
    results = store.ingest_window(conn, entries, T0, T0 + 8 * URL_STEP, aliases, download,
                                  lambda: NOW, 3)  # fmt: skip
    assert [r.status for r in results] == ["ok"] * 8
    assert [r.file_url for r in results] == urls
    assert peak[0] <= 3  # never more than `workers` downloads at once


def test_ingest_file_stamps_its_download_while_it_holds_the_write_lock(conn, aliases, db_path):
    """Backlog #871: a run's vintage (`cluster.read_vintage`) holds only if every file's
    `fetched_at` is taken while its transaction holds SQLite's write lock, on every path that
    stamps: ok, a failed download and a bad checksum. (`record_missing_slot` is handed its time
    before its transaction; it writes no sightings, so no vintage depends on it.)"""
    import requests

    from domains.news.gdelt import FileGone

    def locked_clock():
        other = sqlite3.connect(db_path, timeout=0)
        try:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                other.execute("BEGIN IMMEDIATE")
        finally:
            other.close()
        stamps.append(True)
        return NOW

    def gone(_):
        raise FileGone("404")

    def offline(_):
        raise requests.ConnectionError("offline")

    stamps: list[bool] = []
    ok, content = gkg_file(URL1, [gkg_line("https://a.com/1", ["microsoft"], "Microsoft t")])
    bad = MasterEntry(URL2, ok.size, "0" * 32)
    third = MasterEntry(URL1.replace("150000", "153000"), 1, "0" * 32)
    fourth = MasterEntry(URL1.replace("150000", "154500"), 1, "0" * 32)
    assert store.ingest_file(conn, ok, aliases, lambda _: content, locked_clock).status == "ok"
    assert store.ingest_file(conn, bad, aliases, lambda _: content, locked_clock).status == (
        "bad_md5"
    )
    assert store.ingest_file(conn, third, aliases, gone, locked_clock).status == "missing"
    assert store.ingest_file(conn, fourth, aliases, offline, locked_clock).status == "fetch_error"
    assert len(stamps) == 4


def test_a_missing_slot_never_replaces_a_file_already_read(conn, aliases):
    """Backlog #873: a slot the master list no longer names keeps its stored file. Marking it
    missing would restamp `fetched_at` and drop its sightings from every earlier vintage."""
    entry, content = gkg_file(URL1, [gkg_line("https://a.com/1", ["microsoft"], "Microsoft t")])
    assert store.ingest_file(conn, entry, aliases, lambda _: content, lambda: NOW).status == "ok"

    def stored():
        row = conn.execute(
            "SELECT status, md5, rows_total, rows_kept, aliases_sha256, fetched_at "
            "FROM news_files WHERE file_url = ?",
            (URL1,),
        ).fetchone()
        sightings = conn.execute(
            "SELECT COUNT(*) FROM article_sightings WHERE file_url = ?", (URL1,)
        ).fetchone()[0]
        return tuple(row), sightings

    before = stored()
    assert before[0][0] == "ok" and before[1] == 1
    later = NOW + timedelta(days=3)
    assert store.record_missing_slot(conn, T0, aliases, later).status == "skipped"
    # the same through a window whose master list has lost the file
    [result] = store.ingest_window(conn, {}, T0, T0 + URL_STEP, aliases, lambda _: 1 / 0,
                                   lambda: later)  # fmt: skip
    assert (result.file_url, result.status) == (URL1, "skipped")
    assert stored() == before
    assert not conn.in_transaction


def test_a_missing_slot_still_replaces_a_file_that_failed(conn, aliases):
    """Only a read file is kept: a failed download or a bad checksum holds no sightings, and
    becomes missing when the master list no longer names it."""
    entry, content = gkg_file(URL1, [gkg_line("https://a.com/1", ["microsoft"], "t")])
    wrong = MasterEntry(entry.url, entry.size, "0" * 32)
    assert store.ingest_file(conn, wrong, aliases, lambda _: content, lambda: NOW).status == (
        "bad_md5"
    )
    later = NOW + timedelta(days=3)
    assert store.record_missing_slot(conn, T0, aliases, later).status == "missing"
    row = conn.execute(
        "SELECT status, fetched_at FROM news_files WHERE file_url = ?", (URL1,)
    ).fetchone()
    assert tuple(row) == ("missing", store.iso(later))


# -- backlog #877: a stale file the master list no longer names ------------------------------


def _contoso_file():
    """The same slot's file with a second article that only the wider alias set matches."""
    lines = [
        gkg_line("https://a.com/1", ["microsoft"], "t"),
        gkg_line("https://a.com/2", ["contoso"], "u"),
    ]
    return gkg_file(URL1, lines)


def test_stored_entry_is_rebuilt_from_an_ok_rows_own_checksum(conn, aliases):
    entry, content = gkg_file(URL1, [gkg_line("https://a.com/1", ["microsoft"], "t")])
    assert store.stored_entry(conn, URL1) is None  # no row
    store.ingest_file(conn, entry, aliases, lambda _: content, lambda: NOW)
    assert store.stored_entry(conn, URL1) == MasterEntry(URL1, 0, entry.md5)
    store.ingest_file(conn, MasterEntry(URL2, 1, "0" * 32), aliases, lambda _: content,
                      lambda: NOW)  # fmt: skip
    assert store.stored_entry(conn, URL2) is None  # bad_md5: not a file that was read


def test_a_stale_unlisted_file_is_read_again_from_its_stored_checksum(conn, aliases, tmp_path):
    """Before #877 the slot was `skipped` forever, so the window never counted as read under
    the new alias set."""
    lines = [
        gkg_line("https://a.com/1", ["microsoft"], "t"),
        gkg_line("https://a.com/2", ["contoso"], "u"),
    ]
    entry, content = gkg_file(URL1, lines)
    store.ingest_file(conn, entry, aliases, lambda _: content, lambda: NOW)
    assert conn.execute("SELECT COUNT(*) FROM article_sightings").fetchone()[0] == 1
    extra = tmp_path / "aliases.csv"
    extra.write_text(matching.ALIASES_PATH.read_text() + "MSFT,contoso,subsidiary,,made up\n")
    wider = matching.load_aliases(conn, extra)
    later = NOW + timedelta(days=3)
    asked = []

    def serve(url):
        asked.append(url)
        return content

    [result] = store.ingest_window(conn, {}, T0, T0 + URL_STEP, wider, serve, lambda: later)
    assert (result.file_url, result.status, result.rows_kept) == (URL1, "ok", 2)
    assert asked == [URL1]  # the slot's fixed URL, without the master list
    row = conn.execute("SELECT status, md5, aliases_sha256, fetched_at FROM news_files").fetchone()
    assert tuple(row) == ("ok", entry.md5, wider.sha256, store.iso(later))
    assert store.stale_files(conn, wider) == []
    # read under this alias set now: skipped without a download
    [again] = store.ingest_window(conn, {}, T0, T0 + URL_STEP, wider, lambda _: 1 / 0,
                                  lambda: later)  # fmt: skip
    assert again.status == "skipped"


@pytest.mark.parametrize("failure", ["changed bytes", "gone", "fetch error", "broken zip"])
def test_a_stale_unlisted_file_that_cant_be_read_keeps_its_rows(conn, aliases, tmp_path, failure):
    import requests

    from domains.news.gdelt import FileGone

    entry, content, wider = _read_then_widen(conn, aliases, tmp_path)
    before = _file_state(conn)

    def serve(_):
        if failure == "gone":
            raise FileGone(URL1)
        if failure == "fetch error":
            raise requests.ConnectionError("offline")
        return content + b"x"

    expected = {"changed bytes": "bad_md5", "gone": "missing", "fetch error": "fetch_error"}
    if failure == "broken zip":  # bytes whose MD5 is the stored one but won't unpack
        conn.execute("UPDATE news_files SET md5 = ?", (hashlib.md5(b"no").hexdigest(),))  # noqa: S324
        conn.commit()
        before = _file_state(conn)
        serve = lambda _: b"no"  # noqa: E731
        expected[failure] = "bad_zip"
    later = NOW + timedelta(days=3)
    [result] = store.ingest_window(conn, {}, T0, T0 + URL_STEP, wider, serve, lambda: later)
    assert result.status == expected[failure]
    assert _file_state(conn) == before  # status, alias set, stamp, counts, sightings, matches
    assert store.stale_files(conn, wider) == [URL1]  # still to be read again


def test_a_current_or_failed_unlisted_slot_is_unchanged_by_877(conn, aliases):
    entry, content = gkg_file(URL1, [gkg_line("https://a.com/1", ["microsoft"], "t")])
    store.ingest_file(conn, entry, aliases, lambda _: content, lambda: NOW)
    store.ingest_file(conn, MasterEntry(URL2, 1, "0" * 32), aliases, lambda _: content,
                      lambda: NOW)  # fmt: skip
    results = store.ingest_window(conn, {}, T0, T0 + 2 * URL_STEP, aliases, lambda _: 1 / 0,
                                  lambda: NOW)  # fmt: skip
    assert [(r.file_url, r.status) for r in results] == [(URL1, "skipped"), (URL2, "missing")]


def test_a_stale_unlisted_file_read_again_is_a_changed_input_for_a_run_that_read_it(
    conn, aliases, tmp_path
):
    """Analyst, #877 review: as for any `rematch` (#866), the re-read clears the old sightings
    and moves the stamp, so a run that read them says so loudly."""
    from domains.news import cluster

    entry, content = _contoso_file()
    store.ingest_file(conn, entry, aliases, lambda _: content, lambda: NOW)
    extra = tmp_path / "aliases.csv"
    extra.write_text(matching.ALIASES_PATH.read_text() + "MSFT,contoso,subsidiary,,made up\n")
    wider = matching.load_aliases(conn, extra)
    run = cluster.run_events(conn, MSFT, date(2022, 6, 2), wider)
    assert cluster.rebuild(conn, run, wider) == []
    later = datetime.now(UTC) + timedelta(days=1)
    store.ingest_window(conn, {}, T0, T0 + URL_STEP, wider, lambda _: content, lambda: later)
    assert cluster.rebuild(conn, run, wider)[0].startswith("input changed")


def _gone_rows(conn):
    return [tuple(r) for r in conn.execute("SELECT * FROM news_files_gone ORDER BY file_url")]


@pytest.mark.parametrize("listed", [True, False], ids=["listed", "unlisted"])
def test_a_stale_file_gone_from_the_server_is_recorded_once(conn, aliases, tmp_path, listed):
    from domains.news.gdelt import FileGone

    entry, _, wider = _read_then_widen(conn, aliases, tmp_path)
    before = _file_state(conn)

    def gone(url):
        raise FileGone(url)

    master = {T0: entry} if listed else {}
    later = NOW + timedelta(days=3)
    [result] = store.ingest_window(conn, master, T0, T0 + URL_STEP, wider, gone, lambda: later)
    assert result.status == "missing"
    assert _file_state(conn) == before  # rows and stamp kept
    assert _gone_rows(conn) == [(URL1, wider.sha256, store.iso(later))]
    store.ingest_window(conn, master, T0, T0 + URL_STEP, wider, gone, lambda: later + URL_STEP)
    assert _gone_rows(conn) == [(URL1, wider.sha256, store.iso(later))]  # the first 404 stands
    assert store.stale_files(conn, wider) == [URL1]  # `rematch` still tries again
    assert not conn.in_transaction


@pytest.mark.parametrize("failure", ["changed bytes", "fetch error", "broken zip"])
def test_only_a_404_records_a_stale_file_as_gone(conn, aliases, tmp_path, failure):
    import requests

    entry, content, wider = _read_then_widen(conn, aliases, tmp_path)

    def serve(_):
        if failure == "fetch error":
            raise requests.ConnectionError("offline")
        return b"no" if failure == "broken zip" else content + b"x"

    if failure == "broken zip":
        conn.execute("UPDATE news_files SET md5 = ?", (hashlib.md5(b"no").hexdigest(),))  # noqa: S324
        conn.commit()
    store.ingest_window(conn, {}, T0, T0 + URL_STEP, wider, serve, lambda: NOW)
    assert _gone_rows(conn) == []


def test_a_first_download_or_a_current_file_gone_records_nothing(conn, aliases):
    from domains.news.gdelt import FileGone

    entry, content = gkg_file(URL1, [gkg_line("https://a.com/1", ["microsoft"], "t")])

    def gone(url):
        raise FileGone(url)

    assert store.ingest_file(conn, entry, aliases, gone, lambda: NOW).status == "missing"
    store.ingest_file(conn, entry, aliases, lambda _: content, lambda: NOW)
    assert store.ingest_file(conn, entry, aliases, gone, lambda: NOW).status == "skipped"
    assert _gone_rows(conn) == []


def test_a_gone_row_counts_again_if_its_alias_set_comes_back(conn, aliases, tmp_path):
    """Analyst, #877 review: the row is evidence for its alias set, so setting `aliases.csv`
    back to that list makes it count again (accepted, design Step 2 item 5)."""
    from domains.news.gdelt import FileGone
    from domains.orchestration.nodes import _older_names

    def gone(url):
        raise FileGone(url)

    entry, content, wider = _read_then_widen(conn, aliases, tmp_path)
    store.ingest_window(conn, {}, T0, T0 + URL_STEP, wider, gone, lambda: NOW)
    assert _older_names(conn, T0, T0 + URL_STEP, wider) == {store.iso(T0)}
    assert _older_names(conn, T0, T0 + URL_STEP, aliases) == set()  # current under the old set
    # read under the wider set after all, then the list goes back to the old one and forward
    store.ingest_file(conn, store.stored_entry(conn, URL1), wider, lambda _: content, lambda: NOW)
    assert _older_names(conn, T0, T0 + URL_STEP, wider) == set()  # current: read, not gone
    store.ingest_file(conn, store.stored_entry(conn, URL1), aliases, lambda _: content,
                      lambda: NOW)  # fmt: skip
    assert _older_names(conn, T0, T0 + URL_STEP, wider) == {store.iso(T0)}  # counts again
