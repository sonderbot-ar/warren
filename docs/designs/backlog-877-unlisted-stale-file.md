# Backlog #877: a news file read under an old name list, whose slot GDELT no longer lists

Status: built (dec.16.2026), PR open. Branch `backlog-877-unlisted-stale-file`. From the #873 design review (analyst). Low priority: today the database holds one alias set, so no file is stale.

## Problem

A news file is read once per alias set (the list of company names, `domains/news/aliases.csv`, hashed as `aliases_sha256`). When the list changes, every file read under the old list is *stale*: `rematch` reads it again, and an event run's window counts only files read under the current list.

Since #873, a 15-minute slot that the GDELT master list no longer names keeps a file already read (`ok`) and reports `skipped` (`store.record_missing_slot`, `domains/news/store.py:171-186`), so older runs' sightings are not lost. If that file is stale, two things break:

1. `rematch` crashes: it looks the file up in the master list (`master[url]`, `domains/news/__main__.py:78`) and raises `KeyError`. Every other stale file in the same run is left unread too.
2. The window is never read. `_window_read` (`domains/orchestration/nodes.py:231-246`) counts a slot only when its file is `ok` or `missing` under the current list. Online, `ingest_window` skips the slot every time (it is not in the master list), so the window stays unread on every run; offline, `fetch_news` raises `PipelineError` every time (`nodes.py:262-267`).

## Plan

**Step 0. This doc and its review.** Explainer and analyst. Exit: review recorded below.

**Step 1. Read a stale, unlisted file again from its own stored checksum (`domains/news/store.py`, `domains/news/__main__.py`).**

1. `stored_entry(conn, url) -> MasterEntry | None`: for an `ok` row, a `MasterEntry` built from the row's own `md5` (the master list's checksum when the file was first read) and size 0 (no check reads the size; `gdelt.check_md5` reads only the MD5). `None` for any other row. The file's URL is fixed by its slot (`FILE_URL`), so it can be downloaded without the master list.
2. `ingest_window`: for each slot the master list lacks, if the stored row is `ok` and stale, it calls `ingest_file` with `stored_entry` and the window's downloader, instead of `record_missing_slot`, one file at a time after the listed files (such files are rare; they don't take the download pool's slots). The result is `ingest_file`'s own (`ok`, or the failure kept beside the old rows). `stored_entry` returns `None` for a row with no MD5 (none exists: every `ok` row is written from `entry.md5`, `store.py:151`), and the slot goes to `record_missing_slot` as now. Every rule of `ingest_file` holds: the bytes must match the stored MD5 before anything is cleared (#876); a download that fails, a bad checksum, a broken zip or a file gone from the server keeps the old rows and stamp (#879). An `ok` row that is current is `skipped` as now; a non-`ok` row becomes `missing` as now.
3. `rematch`: `master.get(url)` or else `stored_entry(conn, url)`, so a stale file the list no longer names is read the same way and no `KeyError` stops the rest.
4. Known effect, as for any `rematch` (#866, `docs/designs/backlog-866-event-run-rebuild.md`): reading a file again clears its old sightings and moves its `fetched_at`, so an event run that read the old sightings fails `rebuild-events` with "input changed", loudly. Runs under the old list already fail with "aliases changed" (`cluster.py:365`); an online run under the new list can have read the old sightings, because `fetch_news` goes on after an unread window (`nodes.py:270-280`). This now reaches files the master list no longer names, as it already did for listed ones.

Tests (`tests/news/test_store.py`, `tests/news/test_report.py`): a stale `ok` file whose slot the list lacks is read again under the new list through `ingest_window` (new sightings, new list, new stamp) when the server still has the same bytes; through `rematch` too, with a second stale file in the list also read; the server's bytes failing the stored MD5, a gone file and a failed download each keep the old rows and stamp; a current `ok` file is still `skipped` without a download; a second stale file in the *master* list is still read by `rematch` after the unlisted one; an event run that read the old sightings fails `rebuild` with "input changed" after the re-read; the #873 test unchanged.

Exit: the `KeyError` and the always-unread window are gone whenever GDELT still serves the file.

**Step 2. A stale file GDELT no longer serves at all (migration 0029, `store.py`, `nodes.py`, `report.py`).**

If the server answers that a stale `ok` file is gone (`FileGone`: a 404 or 410), listed in the master list or not, it can never be read under the current list. Then the slot is counted as read, with the rows it holds, and the run says so.

1. Migration `0029_news_file_gone.sql`: a new table `news_files_gone (file_url TEXT NOT NULL REFERENCES news_files (file_url), aliases_sha256 TEXT NOT NULL, checked_at TEXT NOT NULL, PRIMARY KEY (file_url, aliases_sha256))`. A new table only; no existing row changes. A comment says it is the second table that refers to `news_files`, so any later rebuild of `news_files` (the 0011 and 0028 pattern) must keep it valid. Tested in `tests/shared_kernel/test_migration_0029.py` on a database built to migration 0028.
2. Where it is written: in `ingest_file`, on the branch that keeps an `ok` file's rows after a failed read (`store.py:141-144`), when the failure is `missing` (`FileGone`) and the row is stale, one row is inserted for the current list (`INSERT OR IGNORE`, so the first check's time stands), in its own transaction. So `ingest_window` (listed or not) and `rematch` both record it. A fetch error, a bad checksum or a broken zip records nothing: those may pass later. One 404 is enough: GDELT's file URLs are fixed by slot, and a 404 there means the file is gone; `rematch` still lists the file and tries again.
3. `_window_read` counts a slot as read when its file is `ok` under an older list and has a `news_files_gone` row for the current list. An offline run relies on a row written by an earlier online run or `rematch`; with none, it fails as now.
4. The count is not put in `news_files` (that field is files by status, `orchestration/state.py:56`, and the file is already counted under `ok`). `fetch_news` returns a separate `news_older_names`: the number of slots in the window counted read by item 3. The state gains the field (default 0) and the pipeline report adds a line only when it is above 0: "news files read under an older list of company names and gone from GDELT: N (an article about a company only the new list names is not seen in those 15-minute slots)". It counts slots, not companies: the old list's matches are kept.
5. A file that comes back is read normally by `rematch` (Step 1) and is then current, so item 3 no longer applies to it; its `news_files_gone` row stays as a record. If `aliases.csv` is later set back to a list that has a gone row, that row counts again; this is accepted (the row is evidence for that list) and tested.

Tests: migration 0029; a gone stale file, listed or unlisted, gets one `news_files_gone` row and keeps its rows and stamp; a fetch error, bad checksum or broken zip none; a second 404 keeps the first time; `_window_read` and an offline `fetch_news` accept the window with `news_older_names` 1; a window with an unchecked stale file still fails offline; a file that comes back is read and the count drops to 0; the report line present at 1 and absent at 0.

Exit: an offline run no longer fails forever on a slot GDELT dropped, and says what it read instead.

## Alternatives considered

- **Re-match from stored rows.** Warren keeps only the rows that matched a company under the old list (`store_records`), so an article about a newly named company was never stored. Not possible without the file.
- **Count every stale unlisted file as read, with no download.** Simpler, but it would accept a slot whose file GDELT still serves and that could be read properly. Step 1 reads it; only a file proven gone is accepted.
- **A new `news_files.status` value.** Needs the table rebuilt for its CHECK (as 0011 and 0028 did) and would overwrite the `ok` status that older vintages read. A side table changes no row.

## Files to change

`domains/news/store.py`, `domains/news/__main__.py`, `domains/orchestration/nodes.py`, `domains/orchestration/report.py`, `shared_kernel/migrations/0029_news_file_gone.sql`, `tests/news/test_store.py`, `tests/news/test_report.py`, `tests/orchestration/test_nodes.py`, `tests/shared_kernel/test_migration_0029.py`, `domains/orchestration/state.py`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.

## Product impact

None. No call, field, code, text or number the app reads changes. The pipeline report gains a count that appears only when a slot was accepted under an older list (never today).

## Review

Design review dec.16.2026 (explainer and analyst; the professor was not asked, as no method or teaching claim changes; the product lead was not asked, as the product impact is none).

- **Analyst: accept with changes, no blockers.** Checked with no objection: re-reading with the stored MD5 (size is never read, every `ok` row has an MD5, a failure returns before clearing), no look-ahead (the new table never feeds `items_as_of`), the migration only creates a table. Taken: the "input changed" effect said and tested (Step 1 item 4); a gone row on any 404 for a stale file, listed or not (Step 2 item 2); one 404 said to be enough; the count kept out of `news_files` in its own field and line; the revert case tested; the foreign-key comment and the migration test. Not taken now: counting only when the run's company's names changed between the two lists. It needs both lists, and only the current one is stored; filed as a backlog idea.
- **Explainer:** restated the design correctly; 15 gaps. Taken: listed and unlisted 404s, where the gone row is written, the `_window_read` and count rules, a file that comes back, offline relying on an earlier online check, the serial order after the pool, the result status, a NULL MD5, which list "a second stale file" is in, the `__main__.py` line (78, not 72), the report wording and tests. Not taken: a version mapping for "version 28" (migrations are numbered, not versions; now "migration 0028").

## Results

- Full suite: 4285 passed, 10 skipped; `ruff check .` and `ruff format --check .` clean. Eight of the nine Step 1 tests fail on `main`'s `store.py` and `__main__.py` (the ninth checks that current and failed slots are unchanged, and passes on both); the Step 2 tests need the new table.
- `tests/shared_kernel/test_migration_0017.py` lists every table added after 0016; `news_files_gone` is added to it (a longer list, nothing relaxed).
- No data needed: today the database holds one alias set, so no stored file is stale and no number, run or report changes.

Gatekeeper (PR #895): GO. 4285 passed, 10 skipped, ruff clean; on `main` with the branch's tests, 18 fail (the Step 1 and Step 2 tests), the skipped count is unchanged, and the only edit to an existing test adds a table to 0017's list. Ideas taken before merge: `rematch` prints a stale file it can't read for want of a checksum (none exists today); the files list corrected (the report test is in `test_nodes.py`). Not taken: an end-to-end snapshot restore test, worth adding when a migration next rebuilds `news_files` (0029's comment says so).
