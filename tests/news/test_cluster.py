"""Clustering articles into events as of a date, event runs and as-of search (M5 Step 3)."""

import random
import sqlite3
import threading
from datetime import UTC, date, datetime, timedelta

import pytest

from domains.news import cluster, matching, store
from domains.news.cluster import Item
from domains.news.gdelt import ArticleRecord
from shared_kernel.database import get_db_connection
from tests.news.test_store import MSFT, NOW

T0 = datetime(2022, 6, 2, 14, tzinfo=UTC)
WORDS = frozenset({"microsoft"})
THEMES = frozenset({"ECON_CURRENCY", "ECON_EARNINGSREPORT", "ECON_FOREIGNINVEST", "FX_RATE"})


def item(n: int, title: str, hours: float = 0, source: str | None = None, themes=THEMES) -> Item:
    return Item(f"a{n:03d}", "f", source or f"outlet{n}.com", T0 + timedelta(hours=hours), title,
                -1.0, frozenset(themes))  # fmt: skip


def test_the_same_story_from_ten_outlets_is_one_event():
    titles = [
        "Microsoft cuts quarterly revenue forecast on strong dollar",
        "Microsoft lowers quarterly revenue forecast citing strong dollar",
        "Strong dollar: Microsoft cuts revenue forecast for quarter",
    ]
    items = [item(n, titles[n % 3], hours=n / 2) for n in range(10)]
    [event] = cluster.cluster(items, WORDS)
    e = cluster.describe(event, MSFT, date(2022, 6, 2))
    assert e["article_count"] == 10 and e["source_count"] == 10


def test_two_unrelated_stories_sharing_themes_are_two_events():
    items = [
        item(1, "Microsoft cuts revenue forecast on strong dollar"),
        item(2, "Microsoft opens new data centre in Poland", hours=1),
    ]
    assert len(cluster.cluster(items, WORDS)) == 2


def test_themes_join_only_with_some_title_overlap():
    a = item(1, "Microsoft forecast cut dollar currency hit")
    b = item(2, "Dollar strength hits forecast for software earnings", hours=1)  # Jaccard 2/9
    events = cluster.cluster([a, b], WORDS)
    assert len(events) == 1 and events[0].joined_by_themes == 1
    assert events[0].themed == {events[0].items[1].article_id}  # the joining article (#859)
    c = item(3, "Software earnings season begins", hours=1, themes=set())
    assert len(cluster.cluster([a, c], WORDS)) == 2


def test_a_gap_over_48_hours_starts_a_new_event():
    items = [item(1, "Microsoft cuts forecast"), item(2, "Microsoft cuts forecast", hours=49)]
    assert len(cluster.cluster(items, WORDS)) == 2


def test_input_order_doesnt_change_events():
    items = [item(n, f"Microsoft story {n // 3} update", hours=n) for n in range(12)]
    shuffled = items[:]
    random.Random(7).shuffle(shuffled)
    ids = lambda evs: [cluster.describe(e, MSFT, date(2022, 6, 2))["event_id"] for e in evs]  # noqa: E731
    assert ids(cluster.cluster(items, WORDS)) == ids(cluster.cluster(shuffled, WORDS))


def write_file(conn, url, title, seen_at, file_url, aliases, fetched_at=NOW):
    """One file's row and its sighting, as an ingest writes them; not committed."""
    conn.execute(
        "INSERT OR IGNORE INTO news_files (file_url, file_ts, status, aliases_sha256, fetched_at) "
        "VALUES (?, ?, 'ok', ?, ?)",
        (file_url, store.iso(seen_at), aliases.sha256, store.iso(fetched_at)),
    )
    record = ArticleRecord(url, "reuters.com", seen_at, title, False, -1.0, ("ECON_CURRENCY",),
                           ("microsoft",), file_url)  # fmt: skip
    store.store_records(conn, [record], aliases)


def add(conn, url, title, seen_at, file_url, aliases, fetched_at=NOW):
    write_file(conn, url, title, seen_at, file_url, aliases, fetched_at)
    conn.commit()


def test_a_story_continuing_after_the_as_of_date_stops_there(conn):
    aliases = matching.load_aliases(conn)
    add(conn, "https://a.com/1", "Microsoft cuts forecast", T0, "f1", aliases)
    # 03:00 UTC on jun.03 is 23:00 on jun.02 in New York: known by jun.02
    add(
        conn,
        "https://b.com/2",
        "Microsoft cuts forecast again",
        datetime(2022, 6, 3, 3, tzinfo=UTC),
        "f2",
        aliases,
    )  # noqa: E501
    add(
        conn,
        "https://c.com/3",
        "Microsoft forecast cut reaction",
        datetime(2022, 6, 3, 5, tzinfo=UTC),
        "f3",
        aliases,
    )  # noqa: E501
    run = cluster.run_events(conn, MSFT, date(2022, 6, 2), aliases)
    [event] = cluster.stored_events(conn, run)
    assert event["article_count"] == 2
    assert [r["title"] for r in cluster.search(conn, "forecast", date(2022, 6, 2), MSFT)] == [
        "Microsoft cuts forecast",
        "Microsoft cuts forecast again",
    ]


def test_the_earliest_sighting_keeps_its_own_title_whatever_the_ingest_order(conn):
    aliases = matching.load_aliases(conn)
    late = datetime(2022, 6, 5, tzinfo=UTC)
    add(conn, "https://a.com/1", "Microsoft: updated headline", late, "f9", aliases)  # seen later
    add(conn, "https://a.com/1", "Microsoft cuts forecast", T0, "f1", aliases)  # ingested second
    [it] = cluster.items_as_of(conn, MSFT, date(2022, 6, 2))
    assert it.title == "Microsoft cuts forecast" and it.seen_at == T0
    [later] = cluster.items_as_of(conn, MSFT, date(2022, 6, 10))
    assert later.title == "Microsoft cuts forecast"  # the earliest sighting, still


def test_an_event_run_rebuilds_and_detects_a_changed_input(conn):
    aliases = matching.load_aliases(conn)
    add(conn, "https://a.com/1", "Microsoft cuts forecast", T0, "f1", aliases)
    run = cluster.run_events(conn, MSFT, date(2022, 6, 2), aliases)
    assert cluster.run_events(conn, MSFT, date(2022, 6, 2), aliases) == run  # same input, same run
    assert cluster.rebuild(conn, run, aliases) == []
    other = matching.AliasSet(aliases.aliases, "another alias set")
    assert cluster.rebuild(conn, run, other)[0].startswith("aliases changed")
    assert cluster.run_events(conn, MSFT, date(2022, 6, 2), other) != run
    add(conn, "https://d.com/4", "Microsoft forecast", T0 - timedelta(hours=1), "f0", aliases)
    assert cluster.rebuild(conn, run, aliases)[0].startswith("input changed")


def _created_at(conn, run):
    stamp = conn.execute("SELECT created_at FROM event_runs WHERE event_run_id = ?", (run,))
    return datetime.fromisoformat(stamp.fetchone()[0])


def test_a_run_is_stamped_with_the_moment_it_read_its_sightings(conn):
    aliases = matching.load_aliases(conn)
    add(conn, "https://a.com/1", "Microsoft cuts forecast", T0, "f1", aliases)
    before = datetime.now(UTC).replace(microsecond=0)
    run = cluster.run_events(conn, MSFT, date(2022, 6, 2), aliases)
    assert before <= _created_at(conn, run) <= datetime.now(UTC)


def test_a_later_download_of_older_news_leaves_a_stored_run_rebuildable(conn):
    """Backlog #866: a file downloaded after a run can hold sightings GDELT saw before the as-of
    date. The stored run never read them, so `rebuild` reads only files downloaded by the run;
    a new run reads them and is a new run."""
    aliases = matching.load_aliases(conn)
    as_of, first = date(2022, 6, 2), NOW - timedelta(days=10)
    add(conn, "https://a.com/1", "Microsoft cuts forecast", T0, "f1", aliases, fetched_at=first)
    run = cluster.run_events(conn, MSFT, as_of, aliases)
    # the run was made between the two downloads, as the 26 case runs were (nov.01.2026)
    made = store.iso(NOW - timedelta(days=5))
    conn.execute("UPDATE event_runs SET created_at = ? WHERE event_run_id = ?", (made, run))
    add(conn, "https://d.com/4", "Microsoft cuts forecast again", T0 - timedelta(hours=1), "f0",
        aliases)  # fmt: skip
    # the same article seen earlier, in another later file: its earliest sighting moves
    add(conn, "https://a.com/1", "Microsoft forecast", T0 - timedelta(hours=2), "f-1", aliases)
    assert len(cluster.items_as_of(conn, MSFT, as_of)) == 2
    [read] = cluster.items_as_of(conn, MSFT, as_of, read_by=made)
    assert read.file_url == "f1" and read.seen_at == T0
    assert cluster.rebuild(conn, run, aliases) == []
    [event] = cluster.stored_events(conn, run)
    assert event["article_count"] == 1
    fresh = cluster.run_events(conn, MSFT, as_of, aliases)
    assert fresh != run and cluster.stored_events(conn, fresh)[0]["article_count"] == 2
    assert cluster.rebuild(conn, fresh, aliases) == []


def test_a_file_downloaded_in_the_same_second_as_the_read_counts_as_read(conn):
    """The bound is `fetched_at <= created_at`: a file stamped in the run's own second was there
    when the run read (`read_vintage` holds ingests off until that second has passed), so it
    stays in the rebuild."""
    aliases = matching.load_aliases(conn)
    add(conn, "https://a.com/1", "Microsoft cuts forecast", T0, "f1", aliases)
    run = cluster.run_events(conn, MSFT, date(2022, 6, 2), aliases)
    stamp = store.iso(_created_at(conn, run))
    conn.execute("UPDATE news_files SET fetched_at = ? WHERE file_url = 'f1'", (stamp,))
    assert len(cluster.items_as_of(conn, MSFT, date(2022, 6, 2), read_by=stamp)) == 1
    assert cluster.rebuild(conn, run, aliases) == []


def test_a_file_downloaded_again_after_the_run_is_a_changed_input(conn):
    """Downloading a file again (`rematch`) replaces its sightings and moves its download time,
    so the run can no longer be shown to read the same sightings: `rebuild` says so."""
    aliases = matching.load_aliases(conn)
    add(conn, "https://a.com/1", "Microsoft cuts forecast", T0, "f1", aliases)
    run = cluster.run_events(conn, MSFT, date(2022, 6, 2), aliases)
    later = store.iso(_created_at(conn, run) + timedelta(days=1))
    conn.execute("UPDATE news_files SET fetched_at = ? WHERE file_url = 'f1'", (later,))
    assert cluster.rebuild(conn, run, aliases)[0].startswith("input changed")


def test_search_returns_each_article_once_with_its_earliest_sighting(conn):
    aliases = matching.load_aliases(conn)
    add(conn, "https://a.com/1", "Microsoft forecast cut", T0, "f1", aliases)
    add(
        conn,
        "https://a.com/1",
        "Microsoft forecast cut, updated",
        T0 + timedelta(hours=2),
        "f2",
        aliases,
    )  # noqa: E501
    [hit] = cluster.search(conn, "forecast", date(2022, 6, 2), MSFT)
    assert hit["title"] == "Microsoft forecast cut"


def scan_every_event(items, words, params=cluster.PARAMS):
    """The plain single pass, checking every open event: the reference the indexed one matches."""
    events = []
    window = timedelta(hours=params["window_hours"])
    for item in sorted(items, key=lambda i: (i.seen_at, i.article_id)):
        mine = cluster.tokens(item.title, words)
        best, best_score, by_themes = None, -1.0, False
        for event in events:
            if item.seen_at - event.last_seen > window:
                continue
            score = cluster.jaccard(mine, event.tokens)
            joins = score >= params["title_jaccard"]
            themed = (
                not joins
                and score >= params["joint_jaccard"]
                and len(item.themes & event.themes) >= params["shared_themes"]
            )
            if (joins or themed) and score > best_score:
                best, best_score, by_themes = event, score, themed
        if best is None:
            best = cluster.Event()
            events.append(best)
        elif by_themes:
            best.joined_by_themes += 1
            best.themed.add(item.article_id)
        best.items.append(item)
        if len(best.items) <= cluster.SEED_ARTICLES:
            best.tokens |= mine
            best.themes |= item.themes
    return events


def test_the_word_index_gives_exactly_the_events_of_a_full_scan():
    rng = random.Random(11)
    vocab = [f"w{i}" for i in range(40)]
    themes = [f"T{i}" for i in range(8)]
    start = datetime(2022, 6, 1, tzinfo=UTC)
    items = [
        Item(f"a{i:04d}", "f", "s", start + timedelta(minutes=rng.randrange(0, 60 * 24 * 9)),
             " ".join(rng.sample(vocab, rng.randrange(0, 6))) or None, None,
             frozenset(rng.sample(themes, rng.randrange(0, 5))))
        for i in range(1500)
    ]  # fmt: skip
    fast = cluster.cluster(items, frozenset())
    slow = scan_every_event(items, frozenset())
    assert [[i.article_id for i in e.items] for e in fast] == [
        [i.article_id for i in e.items] for e in slow
    ]
    assert [e.joined_by_themes for e in fast] == [e.joined_by_themes for e in slow]
    assert [e.themed for e in fast] == [e.themed for e in slow]
    assert all(len(e.themed) == e.joined_by_themes for e in fast)
    assert sum(e.joined_by_themes for e in fast) > 0  # the theme branch is exercised
    assert len(fast) < len(items)  # some joins happened, so the test exercises them


# Backlog #871: ingests and event runs at the same time. A run reads a vintage: the files whose
# download stamp is at or before its moment are exactly the files its read saw.


def _try_write_lock(db_path) -> bool:
    """Whether another connection can take the write lock right now, without waiting."""
    other = sqlite3.connect(db_path, timeout=0, isolation_level=None)
    try:
        other.execute("BEGIN IMMEDIATE")
        other.execute("ROLLBACK")
        return True
    except sqlite3.OperationalError as e:
        assert "locked" in str(e)
        return False
    finally:
        other.close()


def test_a_run_waits_for_an_ingest_in_progress_and_reads_its_file(conn, db_path):
    aliases = matching.load_aliases(conn)
    as_of = date(2022, 6, 2)
    add(conn, "https://a.com/1", "Microsoft cuts forecast", T0, "f1", aliases)
    done: dict = {}

    def run() -> None:
        with get_db_connection(db_path) as c:
            done["run"] = cluster.run_events(c, MSFT, as_of, aliases)

    with get_db_connection(db_path) as ingest:
        # stamped and written, not committed: the file's transaction holds the write lock
        write_file(ingest, "https://b.com/2", "Microsoft cuts forecast again", T0, "f2", aliases,
                   fetched_at=datetime.now(UTC))  # fmt: skip
        worker = threading.Thread(target=run)
        worker.start()
        worker.join(0.5)
        assert worker.is_alive()  # waiting for the ingest's commit
        ingest.commit()
    worker.join(10)
    assert not worker.is_alive()
    [event] = cluster.stored_events(conn, done["run"])
    assert event["article_count"] == 2  # the run read the file it waited for
    assert cluster.rebuild(conn, done["run"], aliases) == []


def test_an_ingest_after_the_lock_is_let_go_is_stamped_later_and_not_read(conn, db_path):
    aliases = matching.load_aliases(conn)
    as_of = date(2022, 6, 2)
    add(conn, "https://a.com/1", "Microsoft cuts forecast", T0, "f1", aliases)
    with cluster.read_vintage(conn) as read_at:
        # committed between the pinned snapshot and the read: not seen
        with get_db_connection(db_path) as ingest:
            write_file(ingest, "https://b.com/2", "Microsoft again", T0, "f2", aliases,
                       fetched_at=datetime.now(UTC))  # fmt: skip
            ingest.commit()
        read = cluster.items_as_of(conn, MSFT, as_of)
    assert [i.file_url for i in read] == ["f1"]
    stamp = conn.execute("SELECT fetched_at FROM news_files WHERE file_url = 'f2'").fetchone()[0]
    assert stamp > read_at
    assert cluster.items_as_of(conn, MSFT, as_of, read_by=read_at) == read
    assert len(cluster.items_as_of(conn, MSFT, as_of)) == 2


def test_the_lock_is_held_until_the_clock_leaves_the_runs_second(conn, db_path):
    clock = [datetime(2026, 12, 14, 10, 0, 0, 300000, tzinfo=UTC)]
    # 0.3 s, 0.7, then the clock steps back to 0.5, then 0.9 and 1.3: the second has passed
    steps = [timedelta(seconds=s) for s in (0.4, -0.2, 0.4, 0.4)]
    slept = []

    def sleep(seconds: float) -> None:
        assert not _try_write_lock(db_path)  # no ingest can stamp while the run waits
        slept.append(seconds)
        clock[0] += steps[len(slept) - 1]

    with cluster.read_vintage(conn, lambda: clock[0], sleep) as read_at:
        assert read_at == "2026-12-14T10:00:00Z"
        assert clock[0] >= datetime(2026, 12, 14, 10, 0, 1, tzinfo=UTC)
        assert _try_write_lock(db_path)  # let go before the long read
    assert len(slept) == 4 and all(0 < s <= 1 for s in slept)


def test_the_read_ends_on_every_exit(conn):
    with cluster.read_vintage(conn):
        assert conn.in_transaction
    assert not conn.in_transaction
    with pytest.raises(RuntimeError), cluster.read_vintage(conn):
        raise RuntimeError("clustering failed")
    assert not conn.in_transaction
    conn.execute("DELETE FROM news_files")  # the connection can write again
    conn.commit()


def test_read_vintage_refuses_an_open_transaction_and_a_database_not_in_wal(conn, tmp_path):
    conn.execute("DELETE FROM news_files")
    with pytest.raises(ValueError, match="no open transaction"), cluster.read_vintage(conn):
        pass
    conn.rollback()
    plain = sqlite3.connect(tmp_path / "plain.db")
    try:
        plain.execute("CREATE TABLE news_files (file_url TEXT)")
        plain.commit()
        with pytest.raises(ValueError, match="WAL"), cluster.read_vintage(plain):
            pass
    finally:
        plain.close()


def test_a_database_in_memory_reads_without_a_lock():
    memory = sqlite3.connect(":memory:")
    try:
        with cluster.read_vintage(memory, lambda: NOW) as read_at:
            assert read_at == store.iso(NOW)
    finally:
        memory.close()


def test_the_read_ends_when_letting_go_of_the_lock_fails(conn, monkeypatch):
    """Backlog #873: if the lock's ROLLBACK raises on the way out, the run's read on `conn` is
    rolled back too, so the connection is never left holding an open read."""
    real_connect = sqlite3.connect

    class FailingLetGo:
        def __init__(self, inner):
            self.inner = inner

        def execute(self, sql, *args):
            if sql == "ROLLBACK":
                self.inner.execute(sql)  # the real lock is let go; the error is the test's
                raise sqlite3.OperationalError("disk I/O error")
            return self.inner.execute(sql, *args)

        def close(self):
            self.inner.close()

    monkeypatch.setattr(
        cluster.sqlite3, "connect", lambda *a, **k: FailingLetGo(real_connect(*a, **k))
    )
    clock = [NOW]

    def sleep(seconds: float) -> None:
        clock[0] += timedelta(seconds=seconds)

    with pytest.raises(sqlite3.OperationalError, match="disk I/O"):
        with cluster.read_vintage(conn, lambda: clock[0], sleep):
            pytest.fail("the block must not run when the lock was not let go")
    assert not conn.in_transaction
