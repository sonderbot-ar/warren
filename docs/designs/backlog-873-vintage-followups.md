# Backlog #873: two follow-ups on the news vintage read

Status: merged (dec.14.2026) as v0.10.144, PR #875 (merge `eafd7fa`), after CI and a gatekeeper GO. Branch `backlog-873-vintage-followups`. From the PR #872 gatekeeper (backlog #871, v0.10.143).

## Problem

Since v0.10.143, an event run reads its news inside `cluster.read_vintage` (`domains/news/cluster.py`), and `rebuild` reproduces the run from the files whose `news_files.fetched_at` is at or before the run's `created_at`. The gatekeeper left two notes, both low priority:

1. **A failed let-go leaves the read open.** `read_vintage` holds SQLite's write lock on a second connection while it pins the run's snapshot on `conn`, then lets go with `ROLLBACK`. If that `ROLLBACK` raises on the success path, the exception leaves the function, but `conn`'s read transaction stays open: the next write on `conn` would be refused or would run inside a stale read.
2. **A missing slot could restamp a file already read.** `store.record_missing_slot` records a 15-minute slot that the GDELT master list does not name. It writes with an upsert (`_record_file`, `ON CONFLICT ... DO UPDATE`), so if a file was read (`ok`, with sightings) and a later master list no longer names it, the row becomes `missing` with a new `fetched_at`, while its sightings stay. The design of #871 called this harmless because the function writes no sightings. It is not: the sightings stay but their file's stamp moves later, so every stored run made before the new stamp would lose them on `rebuild` (it says "input changed", loudly, never a false pass), and the coverage report would count a read file as missing. The gatekeeper asked for a test that pins "never replaces an `ok` file that holds sightings"; on today's code that test fails, so this is a fix, not only a test.

On the dec.10 snapshot this has never happened: 37,845 files `ok`, 847 `missing`, and no file other than `ok` holds a sighting (query in *Results*).

## Plan

**Step 0: a failed let-go ends the read.** In `read_vintage`, wrap the lock's `ROLLBACK` so that if it raises, `conn.rollback()` runs before the error goes on. (If the pinning already failed, `conn.rollback()` has run once; a second call on a connection with no transaction does nothing.) Test: a lock connection whose `ROLLBACK` raises; the block never runs and `conn.in_transaction` is false afterwards. Exit: the test fails on the old code and passes on the new.

**Step 1: a missing slot keeps a file already read.** `record_missing_slot` (not the shared upsert `_record_file`) first reads the slot's row; if the row is `ok`, it writes nothing and reports `skipped` (the status the ingest already uses for "read before, left alone", and the one `python -m domains.news ingest` already counts). The rule keys on `ok`, not on "holds sightings": an `ok` file that matched no company is kept too, since it was read and dropping it would only make the next run download it again. A failed download or a bad checksum holds no sightings (`ingest_file` clears a file's rows before it records either, `store.py:130-139`) and is still replaced by `missing`. The read is not inside a write transaction (Python's `sqlite3` sends no `BEGIN` before a `SELECT`), the same check-then-write as `ingest_file` (`store.py:116`); with one news writer at a time that is enough. Tests: an `ok` file with a sighting keeps its whole row and its sightings, called directly and through `ingest_window` with a master list that lost the file; a `bad_md5` row becomes `missing` with the new stamp. Exit: the first test fails on the old code and passes on the new (the `bad_md5` test passes on both: it pins the behaviour kept); `python -m pytest -q` and `ruff check .` pass.

## Alternatives considered

- **Only the test the gatekeeper asked for.** It cannot pass without the change, and the change is four lines.
- **Mark the read file `missing` and delete its sightings.** It would make the row honest about today's master list, but it destroys news that was public and read, and breaks every stored run that used it. GDELT dropping a file from its list does not make the file's past contents untrue.
- **Stamp the missing slot inside its transaction (under the write lock).** Not needed once a missing slot never touches a row that holds sightings: no vintage depends on a `missing` row.

## Files to change

- `domains/news/cluster.py`: `read_vintage`'s let-go.
- `domains/news/store.py`: `record_missing_slot`.
- `tests/news/test_cluster.py`, `tests/news/test_store.py`: three tests.

## Product impact

None. No brief question, output, number, run, hash or stamp changes; the ingest's printed counts may show a `skipped` where a `missing` would have been, only for a file GDELT drops from its list after Warren read it.

## Results

- Both new failing tests fail on `main` and pass on the branch (`test_the_read_ends_when_letting_go_of_the_lock_fails`, `test_a_missing_slot_never_replaces_a_file_already_read`).
- The `bad_md5` test (`test_a_missing_slot_still_replaces_a_file_that_failed`) passes on both, as it should.
- On the dec.10 snapshot: `SELECT status, COUNT(*) FROM news_files GROUP BY status` gives 37,845 `ok` and 847 `missing`; `SELECT COUNT(*) FROM news_files f JOIN article_sightings s USING (file_url) WHERE f.status != 'ok'` gives 0. Each status holds one alias set (analyst). No stored run is affected.

## Review

Design review dec.14.2026 (explainer and analyst; the professor was not asked, as no method or teaching claim changes; the product lead was not asked, as the product impact is none).

- **Analyst: accept with changes.** Checked that no other caller is hurt by `skipped` (`__main__.py:59` counts it, `nodes.py:273` ignores results, the coverage report counts stored statuses and `skipped` is never stored) and that `ingest_file` on a 404 after an `ok` read keeps the row (`store.py:126-128`). Taken: the doc said the row is read "inside its transaction"; it is not, wording fixed (Step 1). Filed as backlog (#876 and #877), out of this item's scope: (1) a sibling path, `ingest_file` re-reading an `ok` file under a new alias set clears its sightings and, on a corrupt download, records `bad_md5` with a new stamp (`store.py:130-139`); (2) a consequence of this fix: an `ok` file read under an old alias set whose slot GDELT later drops stays `skipped`, so that window never counts as read under the new set and `rematch` cannot reach it (`nodes.py:240`, `__main__.py:72`, the latter already true). Live risk of both today is nil: the database holds one alias set.
- **Explainer:** restated the design correctly. Taken: the snapshot queries are now in Results; the three tests and the `bad_md5` test's expected result are named; the rule on `ok` without sightings is stated as intended; the line count fixed. Not taken: defining sightings, the lock and the let-go again; they are defined in the #871 design this follows.

Gatekeeper (PR #875): GO. Full suite 4185 passed; the two new tests fail on `main`. Note kept for a later edit: the `record_missing_slot` docstring's last sentence ("its time is taken before its transaction") reads oddly, as `now` is handed in by `ingest_window`.
