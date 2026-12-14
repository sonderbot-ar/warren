# Backlog #871: a news ingest beside an event run can no longer break the run's proof

Status: merged (dec.14.2026) as v0.10.143, PR #872 (merge `19df91f`), after CI and a gatekeeper GO (two notes filed as #873). Branch `backlog-871-download-stamp`. From the #866 review (PR #869, analyst).

## Problem

Since v0.10.142 (#866), `rebuild` reproduces a stored event run from its *news vintage*: the sightings in files whose `news_files.fetched_at` is at or before the run's `created_at`, the moment the run read its sightings (`domains/news/cluster.py`, `items_as_of(read_by=)`). That proof holds only if "stamped by the run's moment" and "visible to the run's read" are the same set of files. Today they need not be:

- An ingest writes one file in one transaction (`store.ingest_file`, `domains/news/store.py:130-147`): it clears the file's old rows, stamps `fetched_at`, stores the sightings, commits. The stamp is taken a fraction of a second before the commit.
- An event run takes its `created_at` with no tie to any ingest (`run_events`, `cluster.py:213`), then reads with one `SELECT`. The database runs in WAL mode (`shared_kernel/database.py:31`), so that `SELECT` sees the commits made before it started, and nothing after.

Two ways it breaks, both loud (the stored hash decides, so `rebuild` says "input changed" for good, never a false pass):

1. **Stamped before, committed after.** An ingest stamps a file at 10:00:00.2 and commits at 10:00:00.8; a run stamps 10:00:00.5 and reads at 10:00:00.6. The run never saw the file; `rebuild` counts it (stamp ≤ run).
2. **Same second, read first.** A run stamps 10:00:00.1 and reads at 10:00:00.2; an ingest stamps at 10:00:00.6 and commits after the read. The run never saw the file, but its stamp is in the run's second, and both are stored to the second (`store.iso`, `%Y-%m-%dT%H:%M:%SZ`), so `rebuild` counts it (`<=`).

The issue proposes stamping `fetched_at` just before the commit. That narrows case 1 but closes neither: a gap between a stamp and a commit always exists, and second-level stamps make any two events in one second look simultaneous.

Today ingests and runs never overlap (closest gap on the dec.10 snapshot: 2 seconds, #866 analyst), so no stored run is affected. The risk is the future: the app (F2) may start runs while a scheduled ingest is filling news.

## Decision

Make the stamp and the read agree by construction, with SQLite's own write lock, instead of by keeping the two jobs apart.

**The rule:** a file is in a run's vintage exactly when its transaction committed before the run's read began, and every such file is stamped at or before the run's second; every later file is stamped in a later second.

**Ingest side (no code change, one test):** `ingest_file` stamps `fetched_at` inside its write transaction, after its first write (`_clear_file`'s `DELETE`, which takes SQLite's write lock even when it matches no row; analyst, tested) on all three paths that stamp: ok, a failed download and a bad checksum (`store.py:129-142`). The download itself happens before, outside the lock. So every stamp on a file that can hold sightings is taken while that file's transaction holds the database's single write lock. `record_missing_slot` is handed its time before its transaction (`store.py:206`, `:166`); it writes no sightings, so no vintage depends on it, and the rule is stated for `ingest_file` only. A test pins this, so a later edit that moves the stamp out of the transaction fails. (`rematch` goes through `ingest_file`; nothing else writes `fetched_at` or `article_sightings`, analyst.)

**Run side (`cluster.read_vintage`, a context manager used by `run_events`):**

1. Open a second connection to the same database file and take the write lock (`BEGIN IMMEDIATE`). It waits for an ingest's file transaction in progress to commit (one file, well under a second; the wait is capped at 60 s and fails loudly). From here no ingest can stamp or commit.
2. On the run's own connection, `BEGIN` a read transaction and pin its snapshot by reading a table, `SELECT 1 FROM news_files LIMIT 1`. In WAL mode the snapshot is fixed at the first read of the database, not at `BEGIN`, and a `SELECT 1` with no table reads nothing and pins nothing (analyst, tested). The snapshot holds every commit made so far and none after.
3. Take the run's moment, `read_at`.
4. Watch the clock (`now()` in a loop with short sleeps, not one sleep computed once) until it is in a later second than `read_at` (at most one second; half a second on average).
5. Release the lock (roll back the second connection; it wrote nothing).
6. The run reads its sightings inside the pinned snapshot (`items_as_of`, unchanged). The read transaction ends (rolled back, it wrote nothing) on every exit from the block, normal or not, before the run writes its rows: a write inside an old snapshot fails at once with "database is locked" (analyst, tested).

Why it holds (premises: one host, one clock that does not step back, the database in WAL mode on a local disk; both stamps are compared as text truncated to the second, so the second is where the boundary falls): an ingest whose transaction committed before step 1 was stamped before step 1, so at or before `read_at`, and is in the snapshot. An ingest that takes the lock after step 5 stamps after step 5, so in a later second than `read_at`, and is not in the snapshot taken at step 2. No ingest can stamp or commit between steps 1 and 5. So `fetched_at <= read_at` is exactly the set of files the run read.

The run's long read (seconds on a big company) happens after step 5, so ingests are blocked only for steps 1 to 5, about half a second per new run, well inside an ingest's 10-second busy wait (`database.py:28`). The second connection is a plain `sqlite3.connect` with its own 60-second busy wait, so a run waits up to a minute for an ingest's file transaction (normally well under a second); past that it raises SQLite's own `OperationalError: database is locked`, as any locked database does today. After step 5 the run's own write waits like any writer, 10 seconds.

The design is the same idea as Spanner's *commit wait* (Corbett et al. 2012, OSDI, §4.1.2): a writer waits out its clock's uncertainty before its timestamp can be seen, so timestamp order matches what readers saw. Here the uncertainty is the one-second grain of the stamp, and it is the run that waits. The run's read is snapshot isolation (Berenson et al. 1995, SIGMOD), and `fetched_at` is a transaction-time column (Snodgrass 1999).

If a premise fails (a clock stepped back by NTP, or the database on a network share, where SQLite's WAL locking is unreliable), the stored hash still decides, so `rebuild` says "input changed": loud, never a false pass. That matters for F2 if the app and an ingest ever share a mounted database.

`read_vintage(conn, now, sleep, lock_timeout)` finds the database file with `PRAGMA database_list`. A database with no file (SQLite in memory) has no second connection: `read_vintage` skips the lock there, since nothing else can write to it. A connection already in a transaction (`conn.in_transaction`) is refused with `ValueError`, because it could hold the write lock itself (a deadlock) or a stale snapshot; no caller does today (analyst: `extract.py:265`, `:339`, `nodes.py:286`, `news/__main__.py:87`). A database not in WAL mode is refused with `ValueError`: there the run's pinned read would block every ingest's commit for the whole read. `run_events` uses the default clock, `datetime.now(UTC)`, the same one `ingest_file` uses.

`rebuild` does not change: it reads with the stored bound, and files committed after a run are stamped later, so a concurrent ingest cannot change what `rebuild` reads for a stored run. A file *downloaded again* (`rematch`) still moves its stamp past the run and makes `rebuild` say "input changed" (the #866 limit, unchanged and loud).

No stored number, run, hash or stamp changes: the 203 stored runs keep their `created_at`, and new runs read the same sightings they would have read before, except in the overlap this item closes.

This is not a new or changed design decision. It makes the reproduce invariant (CLAUDE.md, Decision 2) hold when jobs overlap.

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor; the product lead on *Product impact*. Exit: review recorded below.

**Step 1. The ingest stamps under the write lock** (tests only, `tests/news/test_store.py`). A test passes a `now` clock to `ingest_file` that, when called, tries `BEGIN IMMEDIATE` on a second connection with no wait and checks that it fails with "database is locked"; on the `ok`, bad checksum, file-gone and fetch-error paths. Exit: the test passes on today's code, and fails if the stamp is taken before the transaction (checked once by hand by moving the call).

**Step 2. Runs read a vintage** (`domains/news/cluster.py`). `read_vintage(conn, now=..., sleep=..., lock_timeout=60.0)` as above; `run_events` reads inside it and stamps `created_at` with its `read_at`. The module docstring drops "ingests and event runs must not run at the same time" and says why they now can.

Tests (`tests/news/test_cluster.py`, on a database file, two connections, threads joined with timeouts so a hang fails rather than stalls):
- *An ingest in progress is waited for.* A second connection holds a file's transaction open (stamped, sightings written, not committed); a run started in a thread does not finish until the ingest commits; then the run read the file, and `rebuild` gives no differences.
- *An ingest after the snapshot is stamped later and not read.* Inside `read_vintage`, after it yields, an ingest on another connection commits a new sighting; `items_as_of` inside the block does not see it; its `fetched_at` is after `read_at`; a run built this way rebuilds.
- *The stamp is in the second before the lock is released.* With a fake clock and a fake sleep, `read_vintage` sleeps until the clock passes `read_at`'s second, and the lock is held until then (a second connection's `BEGIN IMMEDIATE` with no wait fails inside the wait, succeeds after the block yields).
- *An ingest between the pin and the read is not seen*: inside the block, before `items_as_of`, another connection commits a file; the read does not see it (the pin reads a table).
- *The read ends on every exit*: after the block and after an exception inside it, `conn.in_transaction` is false and a write succeeds.
- *A connection in a transaction is refused*; *a database not in WAL mode is refused*; *an in-memory database reads without a lock*.
- The existing #866 tests pass unchanged.

Exit: the tests pass; `python -m pytest -q`, `ruff check .` and `ruff format --check .` are clean.

**Step 3. Real check.** On a copy of the restored snapshot: a background process rewrites stored files in a loop, each as an ingest does (one transaction per file: clear, stamp, write its sightings again from the rows it held, with `store.store_records`), with no download, while the main process builds event runs for one company and as-of date after another, each with a fresh alias label so each is a new run; then every run built this way rebuilds. Exit: the count recorded in *Results*. (`rebuild-events --all` on the 203 stored runs is not repeated: `rebuild` does not change and v0.10.142 measured 203 of 203.)

## Results

dec.14.2026, a local copy of snapshot `warren-20261210T104556Z` (schema 27), never saved back. Scripts outside the repo: a writer adds a new file every 0.35 s, each in one transaction that takes the lock, stamps the file, copies one of 400 real Procter & Gamble files' sightings (jun.2023 to feb.2024) seen a few seconds earlier, and holds 0.3 s before it commits, as a real file's write takes time; beside it, event runs for Procter & Gamble as of 2024-02-19 (1,386 articles), one after another for two minutes, each a new run; then every run is rebuilt.

| Read | Runs built | Rebuild | Differ | Files the writer wrote |
|---|---|---|---|---|
| As before this item (moment taken with no lock) | 45 | 0 | **45** | 126 |
| `read_vintage` (code at Step 2) | 37 | **37** | 0 | 129 |

Before the fix every run built beside a busy writer broke its own proof, as the analyst predicted. With the fix all rebuild, and the writer was not slowed (129 files against 126). Runs were slower (37 against 45 in two minutes) by the wait for the next second.

`rebuild-events --all` on the 203 stored runs was not repeated: `rebuild` does not change, and v0.10.142 measured 203 of 203.

## Alternatives considered

1. **Stamp `fetched_at` just before the commit** (the issue's idea). Narrows the gap, does not close it (*Problem*); kept out because the lock makes the stamp's place inside the transaction irrelevant.
2. **Stamp with milliseconds.** Shrinks case 2 but not case 1, and mixes two text formats in a column compared as text (`…00.123Z` sorts before `…00Z`).
3. **Hold the write lock for the whole run.** Simplest proof, but a big run reads for tens of seconds and every ingest's write would time out after 10 s (`database.py:28`).
4. **Store the list of files a run read.** Exact, but a migration and a table with one row per file per run (millions of rows) for what a lock gives for free. Rejected in #866 for the same reason.
5. **Keep the rule "never at the same time" and enforce it** (a lock file, or refuse a run while an ingest is recent). Harder to get right across processes than SQLite's own lock, and it would block the app's runs during a long ingest instead of for half a second.

## Files to change

- `domains/news/cluster.py`: `read_vintage`; `run_events` uses it; docstring.
- `tests/news/test_store.py`, `tests/news/test_cluster.py`.
- `docs/versions.md` and `docs/team-sync.md` after the merge. `docs/build-plan.md` is not changed (a backlog item has no milestone row), nor `shared_kernel/database.py`, nor the Structure Guide (no decision changes).

## Product impact

None. No call, output, field, code or text the app reads is added, renamed or removed; the brief's questions Q1–Q15 (`docs/product/brief.md`) are unaffected. A new event run takes about half a second longer, or longer only while an ingest is writing a file. If a run ever waits past a minute, it fails with SQLite's "database is locked", as any locked database already does; no new code or text reaches the app (product lead: the app shows its uncoded-error state, #511). It lets the app start a run while news is being downloaded without breaking that run's reproduce check.

## Review

dec.14.2026, design stage.

- **Explainer** (13 points to guess): how the snapshot is pinned, how the file is found, how a transaction is detected, the bad-checksum path, the download outside the lock, the clock, the latency claims, the run's own write, the timeout's error, how Step 3 runs the ingest, which docs change, the Structure Guide. All answered above.
- **Analyst: accept with changes.** Tested on throwaway databases: a `DELETE` matching no row takes the write lock; no caller holds a transaction; nothing else writes `fetched_at`; checkpoints never move a reader's snapshot. Blockers, all taken: pin by reading a table (`SELECT 1` pins nothing, tested); state the stamp rule for `ingest_file` only (`record_missing_slot` stamps before its lock); end the read in a `finally`. Ideas taken: the clock premise and a loop on `now()`, the lock connection's timeout, refuse a database not in WAL mode, the network-disk note.
- **Professor: accept with changes.** Snapshot isolation (Berenson et al. 1995), commit wait (Corbett et al. 2012), transaction time (Snodgrass 1999), vintages (Croushore and Stark 2001). Asked for the one-host, one-clock premise, the bad-checksum test and the truncation note: all taken. Lesson idea, "what could you have known, and when", taken for the desk.
- **Product lead: agree.** No call, field, code or text the app reads changes; runs started from the app take about half a second more. Asked which error the app gets if a run's wait fails: SQLite's own, as today (*Product impact*).
