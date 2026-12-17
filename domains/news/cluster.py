"""Grouping a company's articles into events, as of a date (M5).

Single-pass clustering from Topic Detection and Tracking (Allan, Papka & Lavrenko 1998): articles
are read in the order GDELT saw them, and each joins the open event it is most similar to, or
starts a new one. Similarity is Jaccard on title words; shared themes help only alongside some
title overlap, so a busy week can't chain into one event. Only sightings known by the as-of date
are read, and an article is its earliest such sighting, with that sighting's own title. With a
headline rule, only articles whose headline passes it feed events (Step 6).

An event run stores its parameters and a hash of the sightings it read, so `rebuild` can cluster
the same stored sightings again and check every event, the news analogue of reproducing a run
to the cent. A run's `created_at` is the moment it read its sightings, and `rebuild` reads only
files downloaded by then: a later download can add sightings GDELT saw before the as-of date,
which a run built earlier never read (backlog #866). The run is reproduced from its news vintage:
what was public before the as-of date (GDELT's `seen_at`) and downloaded by the run (the file's
`fetched_at`). Both times are stored as `%Y-%m-%dT%H:%M:%SZ` text, compared as text.

Ingests and event runs may run at the same time (backlog #871). An ingest stamps a file while it
holds SQLite's write lock, and a run reads inside `read_vintage`: it takes the write lock, pins a
snapshot, takes its moment, waits for the next second and lets go. So the files stamped by the
run's moment are exactly those its read sees. This assumes one host, one clock that does not step
back, and WAL mode on a local disk; if any fails, `rebuild` says "input changed", never a false
pass.
"""

import hashlib
import json
import re
import sqlite3
import statistics
import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from domains.news.matching import AliasSet, HeadlineRule, about_headline
from domains.news.store import iso
from shared_kernel.calendar import CASE_TZ, known_by
from shared_kernel.code_version import code_version

STOPWORDS = frozenset(
    line.strip()
    for line in (Path(__file__).parent / "stopwords.txt").read_text().splitlines()
    if line.strip() and not line.startswith("#")
)
GENERIC_THEME_PREFIXES = (
    "TAX_", "WB_", "GENERAL_", "EPU_", "USPEC_", "CRISISLEX_", "UNGP_", "SOC_", "MANMADE_",
    "ECON_STOCKMARKET",
)  # fmt: skip
PARAMS = {"window_hours": 48, "title_jaccard": 0.30, "joint_jaccard": 0.15, "shared_themes": 3}
SEED_ARTICLES = 5  # an event's words and themes come from its first five articles


@dataclass(frozen=True)
class Item:
    article_id: str
    file_url: str
    source: str
    seen_at: datetime
    title: str | None
    tone: float | None
    themes: frozenset[str]


@dataclass
class Event:
    items: list[Item] = field(default_factory=list)
    tokens: set[str] = field(default_factory=set)
    themes: set[str] = field(default_factory=set)
    joined_by_themes: int = 0  # joins that needed the theme branch (reported in Step 5)
    themed: set[str] = field(default_factory=set)  # their article ids (backlog #859)

    @property
    def last_seen(self) -> datetime:
        return self.items[-1].seen_at


def tokens(title: str | None, company_words: frozenset[str]) -> set[str]:
    words = re.findall(r"[a-z0-9]+", (title or "").lower())
    return {w for w in words if w not in STOPWORDS and w not in company_words}


def specific_themes(themes: list[str]) -> frozenset[str]:
    return frozenset(t for t in themes if not t.startswith(GENERIC_THEME_PREFIXES))


def jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def company_words(aliases: AliasSet, cik: str) -> frozenset[str]:
    return frozenset(
        w for a in aliases.aliases if a.cik == cik and a.kind != "exclude" for w in a.alias.split()
    )


def items_as_of(
    conn: sqlite3.Connection,
    cik: str,
    as_of: date,
    tz: ZoneInfo = CASE_TZ,
    rule: HeadlineRule | None = None,
    read_by: str | None = None,
) -> list[Item]:
    """Each article matched to the company, as its earliest sighting known by `as_of`; with a
    rule, only those whose headline passes it. With `read_by` (an ISO UTC time, as stored), only
    sightings from files downloaded by then: what a run made at that moment read."""
    sql = """
        SELECT s.article_id, s.file_url, a.source, s.seen_at, s.title, s.tone, s.themes_json
        FROM article_sightings s
        JOIN articles a USING (article_id)
        JOIN article_companies c ON c.article_id = s.article_id AND c.file_url = s.file_url
        WHERE c.cik = ? AND s.seen_at < ?
        """
    args: list = [cik, iso(known_by(as_of, tz))]
    if read_by is not None:
        sql += " AND s.file_url IN (SELECT file_url FROM news_files WHERE fetched_at <= ?)"
        args.append(read_by)
    rows = conn.execute(sql + " ORDER BY s.article_id, s.seen_at, s.file_url", args)
    earliest: dict[str, Item] = {}
    for r in rows:
        if r["article_id"] not in earliest:
            earliest[r["article_id"]] = Item(
                r["article_id"], r["file_url"], r["source"],
                datetime.fromisoformat(r["seen_at"]), r["title"], r["tone"],
                specific_themes(json.loads(r["themes_json"])),
            )  # fmt: skip
    items: list[Item] = list(earliest.values())
    if rule is not None:
        items = [
            i for i in items
            if about_headline(rule, cik, i.title, i.seen_at.astimezone(CASE_TZ).date())
        ]  # fmt: skip
    return sorted(items, key=lambda i: (i.seen_at, i.article_id))


def cluster(items: list[Item], words: frozenset[str], params: dict = PARAMS) -> list[Event]:
    """Items must come sorted by time. An item can only join an event sharing a title word
    (Jaccard is 0 otherwise), so candidates come from a word index, read in creation order so
    ties go to the older event; an event idle longer than the window leaves the index for good.
    """
    events: list[Event] = []
    index: dict[str, set[int]] = {}
    window = timedelta(hours=params["window_hours"])
    for item in sorted(items, key=lambda i: (i.seen_at, i.article_id)):
        mine = tokens(item.title, words)
        best, best_n, best_score, by_themes = None, -1, -1.0, False
        for n in sorted({n for w in mine for n in index.get(w, ())}):
            event = events[n]
            if item.seen_at - event.last_seen > window:
                for w in event.tokens:
                    index[w].discard(n)
                continue
            score = jaccard(mine, event.tokens)
            joins = score >= params["title_jaccard"]
            themed = (
                not joins
                and score >= params["joint_jaccard"]
                and len(item.themes & event.themes) >= params["shared_themes"]
            )
            if (joins or themed) and score > best_score:
                best, best_n, best_score, by_themes = event, n, score, themed
        if best is None:
            best, best_n = Event(), len(events)
            events.append(best)
        elif by_themes:
            best.joined_by_themes += 1
            best.themed.add(item.article_id)
        best.items.append(item)
        if len(best.items) <= SEED_ARTICLES:
            for w in mine - best.tokens:
                index.setdefault(w, set()).add(best_n)
            best.tokens |= mine
            best.themes |= item.themes
    return events


def _sha(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def input_sha256(items: list[Item]) -> str:
    rows = sorted([i.article_id, i.file_url, iso(i.seen_at)] for i in items)
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def describe(event: Event, cik: str, as_of: date) -> dict:
    """The stored fields of an event."""
    first = event.items[0]
    by_domain = Counter(i.source for i in event.items)
    top = min(by_domain, key=lambda d: (-by_domain[d], d))
    tones = [i.tone for i in event.items if i.tone is not None]
    return {
        "event_id": _sha(cik, as_of.isoformat(), first.article_id),
        "first_seen": iso(first.seen_at),
        "last_seen": iso(event.last_seen),
        "article_count": len(event.items),
        "source_count": len(by_domain),
        "label": next(i.title for i in event.items if i.source == top),
        "themes_json": json.dumps(sorted(event.themes)),
        "median_tone": statistics.median(tones) if tones else None,
        "articles": sorted(i.article_id for i in event.items),
    }


VINTAGE_LOCK_TIMEOUT = 60.0  # seconds a run waits for an ingest's file transaction to commit


def _database_file(conn: sqlite3.Connection) -> str | None:
    """The main database's file, or None in memory."""
    for row in conn.execute("PRAGMA database_list"):
        if row[1] == "main":
            return row[2] or None
    return None


@contextmanager
def read_vintage(
    conn: sqlite3.Connection,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], None] = time.sleep,
    lock_timeout: float = VINTAGE_LOCK_TIMEOUT,
) -> Iterator[str]:
    """Read news as a vintage: yields the run's moment (ISO UTC, as stored), and every read on
    `conn` inside the block sees exactly the files whose `fetched_at` is at or before it
    (backlog #871).

    1. A second connection takes SQLite's write lock, so no ingest can stamp or commit a file.
    2. `conn` begins a read and pins its snapshot by reading a table (`SELECT 1` with no table
       pins nothing).
    3. The moment is taken, then the clock is watched until it is in a later second.
    4. The lock is let go; reads inside the block use the pinned snapshot.
    An ingest that committed before step 1 was stamped before it and is in the snapshot; one that
    takes the lock after step 4 is stamped in a later second and is not. The read ends on every
    exit, before the run writes. A database in memory has no other connection, so no lock.
    """
    if conn.in_transaction:
        raise ValueError("read_vintage needs a connection with no open transaction")
    path = _database_file(conn)
    if path is None:
        yield iso(now())
        return
    mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    if str(mode).lower() != "wal":
        raise ValueError(f"read_vintage needs a database in WAL mode, not {mode}")
    lock = sqlite3.connect(path, timeout=lock_timeout, isolation_level=None)
    try:
        lock.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("BEGIN")
            conn.execute("SELECT 1 FROM news_files LIMIT 1").fetchall()
            read_at = iso(now())
            while (t := now()) < datetime.fromisoformat(read_at) + timedelta(seconds=1):
                sleep(max(0.01, 1 - t.microsecond / 1e6))
        except BaseException:
            conn.rollback()
            raise
        finally:
            try:
                lock.execute("ROLLBACK")
            except BaseException:
                conn.rollback()  # the read must not outlive a failed let-go (backlog #873)
                raise
    finally:
        lock.close()
    try:
        yield read_at
    finally:
        conn.rollback()


def run_events(
    conn: sqlite3.Connection,
    cik: str,
    as_of: date,
    aliases: AliasSet,
    tz: ZoneInfo = CASE_TZ,
    params: dict = PARAMS,
    rule: HeadlineRule | None = None,
) -> str:
    """Cluster as of a date and store the run; the same input returns the stored run. The run's
    `created_at` is the moment its sightings were read: `read_vintage`'s, taken before the read."""
    with read_vintage(conn) as read_at:
        items = items_as_of(conn, cik, as_of, tz, rule)
    digest = input_sha256(items)
    # the alias set decides which words are dropped from titles, and the headline rule which
    # articles are read, so both are part of the run
    stored = params | {"aliases_sha256": aliases.sha256}
    if rule is not None:
        stored["headlines_sha256"] = rule.sha256
    params_json = json.dumps(stored, sort_keys=True)
    run_id = _sha(cik, as_of.isoformat(), str(tz), params_json, digest)
    if conn.execute("SELECT 1 FROM event_runs WHERE event_run_id = ?", (run_id,)).fetchone():
        return run_id
    events = [describe(e, cik, as_of) for e in cluster(items, company_words(aliases, cik), params)]
    with conn:
        conn.execute(
            "INSERT INTO event_runs (event_run_id, cik, as_of, tz, params_json, input_sha256, "
            "code_version, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                run_id,
                cik,
                as_of.isoformat(),
                str(tz),
                params_json,
                digest,
                code_version(),
                read_at,
            ),  # fmt: skip
        )
        for e in events:
            conn.execute(
                "INSERT INTO events (event_id, event_run_id, cik, first_seen, last_seen, "
                "article_count, source_count, label, themes_json, median_tone) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (f"{e['event_id']}:{run_id[:12]}", run_id, cik, e["first_seen"], e["last_seen"],
                 e["article_count"], e["source_count"], e["label"], e["themes_json"],
                 e["median_tone"]),
            )  # fmt: skip
            conn.executemany(
                "INSERT INTO event_articles (event_id, article_id) VALUES (?, ?)",
                [(f"{e['event_id']}:{run_id[:12]}", a) for a in e["articles"]],
            )
    return run_id


def stored_events(conn: sqlite3.Connection, run_id: str) -> list[dict]:
    out = []
    for r in conn.execute(
        "SELECT * FROM events WHERE event_run_id = ? ORDER BY first_seen, event_id", (run_id,)
    ):
        articles = [
            a[0]
            for a in conn.execute(
                "SELECT article_id FROM event_articles WHERE event_id = ? ORDER BY article_id",
                (r["event_id"],),
            )
        ]
        out.append({k: r[k] for k in r.keys()} | {"articles": articles})
    return out


def rebuild(
    conn: sqlite3.Connection,
    run_id: str,
    aliases: AliasSet,
    rule: HeadlineRule | dict[str, HeadlineRule] | None = None,
) -> list[str]:
    """Differences between a stored run and clustering its sightings again; empty means equal.
    Only files downloaded by the run's `created_at` are read (backlog #866). `rule` may be every
    known rule by hash (`matching.headline_rules`): the run's own is used (backlog #867)."""
    run = conn.execute("SELECT * FROM event_runs WHERE event_run_id = ?", (run_id,)).fetchone()
    if run is None:
        return [f"no event run {run_id}"]
    as_of, tz = date.fromisoformat(run["as_of"]), ZoneInfo(run["tz"])
    params = json.loads(run["params_json"])
    if isinstance(rule, dict):
        rule = rule.get(params.get("headlines_sha256") or "")
        if rule is None and params.get("headlines_sha256"):
            return ["headline rule changed: the run used a rule no version gives today"]
    if params.get("aliases_sha256") != aliases.sha256:
        return ["aliases changed: the run used another alias set"]
    if params.get("headlines_sha256") != (rule.sha256 if rule else None):
        return ["headline rule changed: the run used another rule, or none"]
    items = items_as_of(conn, run["cik"], as_of, tz, rule, read_by=run["created_at"])
    if input_sha256(items) != run["input_sha256"]:
        return [
            "input changed: the stored sightings known by the as-of date, from files downloaded "
            "by the run, are not the same"
        ]
    fresh = [
        describe(e, run["cik"], as_of)
        for e in cluster(items, company_words(aliases, run["cik"]), params)
    ]
    stored = stored_events(conn, run_id)
    fields = ("first_seen", "last_seen", "article_count", "source_count", "label", "themes_json",
              "median_tone", "articles")  # fmt: skip
    problems = []
    fresh_by_id = {f"{e['event_id']}:{run_id[:12]}": e for e in fresh}
    if set(fresh_by_id) != {s["event_id"] for s in stored}:
        problems.append("result changed: the events are not the same")
    for s in stored:
        e = fresh_by_id.get(s["event_id"])
        if e is not None:
            problems += [f"result changed: {s['event_id']} {f}" for f in fields if e[f] != s[f]]
    return problems


def search(
    conn: sqlite3.Connection, query: str, as_of: date, cik: str | None = None, tz=CASE_TZ
) -> list[sqlite3.Row]:
    """Full-text search over titles known by `as_of`: one row per article, its earliest match."""
    sql = (
        "SELECT s.article_id, MIN(s.seen_at) AS seen_at, s.title FROM sightings_fts f "
        "JOIN article_sightings s ON s.sighting_id = f.rowid "
        "WHERE sightings_fts MATCH ? AND s.seen_at < ?"
    )
    args: list = [query, iso(known_by(as_of, tz))]
    if cik is not None:
        sql += (
            " AND EXISTS (SELECT 1 FROM article_companies c WHERE c.article_id = s.article_id "
            "AND c.file_url = s.file_url AND c.cik = ?)"
        )
        args.append(cik)
    return conn.execute(
        sql + " GROUP BY s.article_id ORDER BY seen_at, s.article_id", args
    ).fetchall()
