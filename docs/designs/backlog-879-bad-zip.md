# Backlog #879: a news file that passes its MD5 but won't unpack no longer stops the window

Status: in progress (dec.15.2026). Branch `backlog-879-bad-zip`. From the #876 design review (analyst).

## Problem

A GDELT file is downloaded, checked against the MD5 in GDELT's master list, unzipped and parsed (`gdelt.read_file`, `domains/news/gdelt.py:170-189`). Since v0.10.145 (#876) the parse happens before anything is cleared, and only a `GdeltError` (the MD5 check) is a recorded status, `bad_md5`.

A download whose MD5 matches but which is not a readable zip (`zipfile.BadZipFile`), holds more than one file (`ValueError` from `[name] = archive.namelist()`), or has a broken compressed stream (`zlib.error`, `EOFError`), raises out of `ingest_file`. That stops:

- `store.ingest_window`, the loop over the ~670 files of a case window, at the broken file, so every later file of the window is left unread for that run;
- `python -m domains.news rematch`, the loop over every stale file;
- the pipeline's `fetch_news` node, so a `main.py run` fails on one broken GDELT file.

No data is lost (nothing is cleared before the parse since #876), but one broken file blocks every file after it, on every run, because the same bytes come back each time: the MD5 matches, so the file really is what GDELT published.

Live risk: none seen. The dec.14 snapshot holds no such file (every `news_files` row is `ok` or `missing`). The case is a GDELT publishing fault that would block a whole window when it happens.

## Plan

**Step 0: a recorded status, `bad_zip`, for a file that passes its MD5 but can't be unpacked.**

1. `gdelt.py`: a new `BadArchive(GdeltError)`, and `BadChecksum(GdeltError)` for the MD5 check, so callers can tell them apart. `read_file` raises `BadArchive` when the bytes are not a zip (`BadZipFile`), when the zip holds other than exactly one file, when a member fails its CRC or its compressed stream (`BadZipFile`, `zlib.error`, `EOFError`), or when its compression or encryption can't be read (`NotImplementedError`, `RuntimeError` from `zipfile`). The message names the file and the cause. A row that won't parse is still counted in `rows_bad` and skipped, as before.
2. Migration `0028_news_bad_zip.sql`: `news_files.status` gains `bad_zip` in its CHECK. SQLite can't change a CHECK in place, so the table is rebuilt with foreign keys off, as `0011` did; every row and column is copied unchanged.
3. `store.ingest_file`: `BadArchive` is recorded `bad_zip`, `BadChecksum` (and any other `GdeltError`) `bad_md5`. The #876 rule holds for both: a file stored `ok` keeps its rows, counts, alias set and stamp, reports the failure, and stays stale for the next rematch; a file never read (or not `ok`) is recorded with the status and its stamp, holding no sightings.
4. A `bad_zip` file is read again on the next run, like `bad_md5` and `fetch_error` (`_needs_read` reads any row not `ok`), so a file GDELT later republishes is picked up. The pipeline's `_window_read` counts only `ok` and `missing` as read, so a window with a `bad_zip` file is fetched again next time, like one with a `bad_md5`.
5. Loud, never silent: `ingest` prints `bad_zip` in its per-window counts; the news data report's coverage table gains a "Bad zip" column; the coverage share counts only `ok`, so a `bad_zip` lowers it and a window under 98% is flagged ⚠, as today.

Tests:

- `tests/news/test_gdelt.py`: `read_file` raises `BadArchive` for bytes that are not a zip, a zip with two files, a zip with none, and a zip whose member's CRC fails; `BadChecksum` for a wrong MD5; both are `GdeltError`s.
- `tests/news/test_store.py`: the #876 test that pinned "a file that passes its MD5 but won't unpack stops the read" (`test_a_file_that_passes_its_md5_but_wont_unpack_stops_the_read_and_keeps_the_rows`) is replaced by one that pins the new rule, which is the point of this item: for the same two cases (not a zip, two files) on a file stored `ok`, `ingest_file` returns `bad_zip` and the file's row, sightings and matches are unchanged, and it stays stale. It keeps the strong half of the old test (nothing changes for the stored file) and replaces only the "raises" half, which this item reverses by design. New: a first download that won't unpack is recorded `bad_zip` with its stamp and no sightings; a window of three files whose middle one is broken stores the first and third (`ok`) and records the middle `bad_zip` (fails on `main`, where the window stops); `rematch`'s loop is the same `ingest_file`, covered by the first test.
- `tests/shared_kernel/test_migration_0028.py`: a version-27 database holding `ok`, `missing`, `fetch_error` and `bad_md5` rows and a sighting upgrades to 28 with every row unchanged and the foreign key intact; a `bad_zip` row is refused before 28 and accepted after; any other status is still refused.
- `tests/news/test_report.py`: the coverage table header names "Bad zip", and a `bad_zip` file counts in that column and lowers the share.

Exit: the window test fails on `main` and passes on the branch; `python -m pytest -q`, `ruff check .` and `ruff format --check .` pass; `python -m shared_kernel.snapshot restore` of the dec.14 snapshot then `apply_migrations` reaches 28 with `news_files` row counts unchanged, if the snapshot is available.

## Alternatives considered

- **Record it as `bad_md5`.** No migration, but the name would be false: the checksum matched. A reader of the coverage report would look for a network or download fault that isn't there.
- **Leave it loud (as #876 chose).** A broken GDELT file stops every later file of the window on every run, until someone edits the code or the data; the window can never be completed. Recording it is still loud: the counts, the report column and the lower coverage share show it.
- **Skip the file for good after one failure.** The same bytes come back each run, so a retry is wasted work, but GDELT does republish files; re-reading a few megabytes per run is cheap and matches `bad_md5` and `fetch_error`.

## Files to change

- `domains/news/gdelt.py`: `BadChecksum`, `BadArchive`; `read_file` wraps the unzip.
- `domains/news/store.py`: `ingest_file` records `bad_zip`; docstrings.
- `domains/news/__main__.py`: `bad_zip` in the ingest counts.
- `domains/news/report.py`: the "Bad zip" coverage column.
- `shared_kernel/migrations/0028_news_bad_zip.sql`.
- Tests in `tests/news/test_gdelt.py`, `tests/news/test_store.py`, `tests/news/test_report.py`, `tests/shared_kernel/test_migration_0028.py`.

## Product impact

None. No brief question, output, number, run, hash or stamp changes. The news data report (an engine report, not shown to students) gains a column.
