# Backlog #879: a news file that passes its MD5 but won't unpack no longer stops the window

Status: merged (dec.15.2026) as v0.10.146, PR #882 (merge `4b70f7d`), after CI and a gatekeeper GO. Branch `backlog-879-bad-zip`. From the #876 design review (analyst).

## Problem

A GDELT file is downloaded, checked against the MD5 in GDELT's master list, unzipped and parsed (`gdelt.read_file`, `domains/news/gdelt.py:170-189`). Since v0.10.145 (#876) the parse happens before anything is cleared, and only a `GdeltError` (the MD5 check) is a recorded status, `bad_md5`.

Terms: a *case window* is the week of news (seven New York days, about 670 fifteen-minute GDELT files) read for one company and date. A file's *stamp* is `fetched_at`, the moment it was stored; stored event runs read only files stamped before they ran (`cluster.read_vintage`). The *#876 rule*: a file already read fine (`ok`) keeps its rows, counts, alias set and stamp when a later download of it can't be used.

A download whose MD5 matches but which can't be unpacked raises out of `ingest_file`, from Python's `zipfile`: not a zip or a failed CRC (`BadZipFile`), other than one file (`ValueError` from `[name] = archive.namelist()`), a damaged deflate, bzip2 or LZMA stream (`zlib.error`, `OSError`, `LZMAError`, `EOFError`), an unknown method or encryption (`NotImplementedError`, `RuntimeError`), a name flagged UTF-8 that isn't (`UnicodeDecodeError`). The method and the flags come from the file's own bytes. That stops:

- `store.ingest_window`, the loop over the ~670 files of a case window, at the broken file, so every later file of the window is left unread for that run;
- `python -m domains.news rematch`, the loop over every stale file;
- the pipeline's `fetch_news` node, so a `main.py run` fails on one broken GDELT file.

No data is lost (nothing is cleared before the parse since #876), but one broken file blocks every file after it, on every run, because the same bytes come back each time: the MD5 matches, so the file really is what GDELT published.

Live risk: none seen, but the case is a GDELT publishing fault that would block a whole window when it happens. Not checked against the stored database (no data needed for this change; see Results).

## Plan

**Step 0: a recorded status, `bad_zip`, for a file that passes its MD5 but can't be unpacked.**

1. `gdelt.py`: a new `BadArchive(GdeltError)`, and `BadChecksum(GdeltError)`, which `check_md5` (called first inside `read_file`) now raises, so callers can tell them apart. `read_file` raises `BadArchive` for any of the errors listed under Problem (`gdelt.ARCHIVE_ERRORS`: `BadZipFile`, `zlib.error`, `LZMAError`, `OSError`, `EOFError`, `RuntimeError`, `ValueError`), caught only around the three lines that open the zip, list it and read its one member, all in memory, so no other fault is caught as a broken file. The message names the file and the cause. Decoding the text and parsing rows stay outside: a row that won't parse is still counted in `rows_bad` and skipped, as before. No other `GdeltError` reaches `ingest_file` today; a future one is recorded `bad_md5`, as on `main`.
2. Migration `0028_news_bad_zip.sql`: `news_files.status` gains `bad_zip` in its CHECK. SQLite can't change a CHECK in place, so the table is rebuilt with foreign keys off, as `0011` did; every row and column is copied unchanged.
3. `store.ingest_file`: `BadArchive` is recorded `bad_zip`, `BadChecksum` (and any other `GdeltError`) `bad_md5`. The #876 rule holds for both: a file stored `ok` keeps its rows, counts, alias set and stamp, reports the failure, and stays stale for the next rematch; a file never read (or not `ok`) is recorded with the status and its stamp, holding no sightings.
4. A `bad_zip` file is downloaded and read again on the next run, like `bad_md5` and `fetch_error` (`_needs_read` reads any row not `ok`), so a file GDELT later republishes is picked up; the cost is one download of a few megabytes per broken file per run. The pipeline's `_window_read` counts only `ok` and `missing` as read, so `main.py run` goes on (the window is fetched, the broken file recorded, the run continues with the rest), and the next run fetches that one file again. An offline run (`--offline`) refuses such a window, as it already does one with a `bad_md5`. On purpose: the MD5 match says the bytes are GDELT's own, which is close to `missing`, but counting it as read would hide a file GDELT may still fix; a refusal offline is the loud side.
5. Loud, never silent: `ingest` prints `bad_zip` in its per-window counts (a dict of counts by status); `rematch` now prints its counts by status too, instead of "N files matched again", which counted a file that kept its old rows as matched (analyst); the news data report's coverage table gains a "Bad zip" column, and its footnote explains Bad MD5 and Bad zip; the coverage share is `ok` files over expected 15-minute slots (`report.coverage`), so a `bad_zip` lowers it and a window under 98% is flagged ⚠ (`report.write_report`), as today.

Tests:

- `tests/news/test_gdelt.py`: `test_a_file_that_passes_its_md5_but_wont_unpack_is_a_bad_archive`, nine cases, each checked to fail underneath with the error named: not a zip, a failed CRC, an LZMA method over deflate bytes (`BadZipFile`), two files and no file (`ValueError`), a damaged deflate stream (`zlib.error`), a bzip2 method (`OSError`), an unknown method (`NotImplementedError`), a name that isn't UTF-8 (`UnicodeDecodeError`); a wrong MD5 raises `BadChecksum`; both are `GdeltError`s.
- `tests/news/test_store.py`: the #876 test that pinned "a file that passes its MD5 but won't unpack stops the read" is replaced by `test_a_file_that_passes_its_md5_but_wont_unpack_is_bad_zip_and_keeps_the_rows`: for the same two cases on a file stored `ok`, `ingest_file` returns `bad_zip`, the row (status, alias set, stamp, counts), sightings and matches are unchanged, and the file stays stale. It keeps the old test's "nothing changes for the stored file" assertion and replaces its "raises" half, which this item reverses by design (the #876 analyst filed it to). New: `test_a_first_download_that_wont_unpack_is_recorded_bad_zip_with_its_stamp`; `test_a_window_with_a_file_that_wont_unpack_reads_every_other_file` (three files, the middle one broken: `ok`, `bad_zip`, `ok`).
- `tests/news/test_report.py`: the coverage test adds a `bad_zip` file and checks its column, the share and the footnote; `test_rematch_prints_a_file_it_could_not_read_again` runs `ingest` then `rematch` under a wider alias set with a broken file served.
- `tests/shared_kernel/test_migration_0028.py`: a version-27 database holding `ok`, `missing`, `fetch_error` and `bad_md5` rows and a sighting upgrades with every row unchanged, every other table and index unchanged and foreign keys intact; `bad_zip` is refused before 0028 and accepted after; any other status is still refused.

Exit: the window test, the first-download test and the kept-rows test fail on `main`'s `store.py` and `gdelt.py` and pass on the branch; `python -m pytest -q`, `ruff check .` and `ruff format --check .` pass.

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
- `domains/news/__main__.py` also: `rematch` prints its counts by status.
- Tests in `tests/news/test_gdelt.py`, `tests/news/test_store.py`, `tests/news/test_report.py`, `tests/shared_kernel/test_migration_0028.py`.

## Product impact

None. No brief question, output, number, run, hash or stamp changes. The new status lives in the news manifest and the news data report, which are engine records for the team, not anything the student app reads (the app reads runs, ranges, figures and events, none of which change).

## Review

Design review dec.15.2026 (explainer and analyst; the professor was not asked, as no method or teaching claim changes; the product lead was not asked, as the product impact is none).

- **Analyst: accept with changes.** Blocker 1, the branch was cut from a stale `main` without #876: rebased onto `1b563f3` before building. Blocker 2, the exception list missed what `zipfile` raises for a bzip2 or LZMA method byte and a bad UTF-8 name (`OSError`, `LZMAError`, `UnicodeDecodeError`): taken, with tests for each (the LZMA case fails its CRC first on Python 3.13; the list keeps `LZMAError` for other versions and streams). Ideas taken: `rematch` prints counts by status; the offline choice stated on purpose (Plan, item 4); footnote lines for Bad MD5 and Bad zip. Checked with no objection: the migration (only `article_sightings` refers to `news_files`), event runs and rebuild, the coverage share, the pipeline, and replacing the #876 test.
- **Explainer:** restated the design correctly. Taken: terms defined (case window, stamp, the #876 rule), where `BadChecksum` is raised, the denominator of the share, what `main.py run` does with a `bad_zip`, re-download cost, the exit tests named. Not taken: a snapshot check in the exit, since the change needs no data and the migration is tested on a built version-27 database; per-step exit structure, as there is one step.

## Results

- Full suite: 4204 passed, 10 skipped; `ruff check .` and `ruff format --check .` clean. The three store tests that need the change fail on `main`'s `store.py` and `gdelt.py` (window, first download, kept rows) and pass on the branch.
- No data needed: the change is to ingest logic and one table's CHECK; the migration is tested on a built version-27 database.

Gatekeeper (PR #882): GO. 4204 passed, 10 skipped, ruff clean; the new store tests fail on `main` (4 failed) and pass on the branch; migration 0028 keeps every row and every other table's SQL. Ideas filed as #883 (guard the catch to the unzip lines; count repeat downloads of a broken file).
