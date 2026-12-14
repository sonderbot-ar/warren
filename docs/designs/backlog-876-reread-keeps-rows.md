# Backlog #876: a corrupt re-download never wipes a file already read

Status: merged (dec.14.2026) as v0.10.145, PR #880 (merge `6cc15bb`), after CI and a gatekeeper GO. Branch `backlog-876-reread-keeps-rows`. From the #873 design review (analyst).

## Problem

A GDELT file is read once per alias set (the list of company names Warren matches news against). When the alias set changes, `store.ingest_file` downloads a file that was read fine (`ok`) again and replaces its rows with the new matches.

Today it clears the old rows before it knows the new download is usable (`domains/news/store.py:130`). If the download arrives but fails its MD5 check (`gdelt.read_file` raises `GdeltError`), the clear is committed (the `except` leaves the `with conn:` block normally, so the transaction commits) and the file is recorded `bad_md5` with a new `fetched_at` (`store.py:136-139`). So one corrupt download:

- deletes sightings that were read correctly and are still true;
- restamps the file later. `rebuild` reproduces a stored event run from the files whose `fetched_at` is at or before the run's `created_at` (`cluster.read_vintage`, v0.10.143), so every run made before the new stamp no longer finds those sightings and its rebuild fails with "input changed" (loud, never a false pass, but the run can no longer be proved);
- breaks the rule the same function already keeps for a 404 or a network error (`store.py:126-128`: a file read fine before keeps its rows when it can't be fetched again), and the rule v0.10.144 (#873) set in `record_missing_slot` for a slot GDELT drops from its list (an `ok` row is left as it is).

Live risk today is nil: the database holds one alias set, so no `ok` file is ever re-read. It becomes real the first time the alias list changes (for example backlog #37, ExxonMobil Holdings).

## Plan

**Step 0: check the download before clearing.** In `ingest_file`, parse the downloaded content (`gdelt.read_file`, which does no database work) before the write transaction opens. If it raises `GdeltError` and the stored row is `ok`, write nothing and report `bad_md5`, the same shape as the 404 path, which reports `missing` and keeps the row. The file stays stale under the new alias set, so `stale_files` still lists it and the next `rematch` or ingest tries again. If there was no row, or the row was not `ok`, behaviour is unchanged: the rows are cleared and `bad_md5` is recorded with its stamp (such a row holds no sightings, as the #873 results showed).

Only `GdeltError` is caught (analyst). Any other error from a file that passed its MD5 (a broken zip, two files in one zip) means GDELT's own file is broken; it stops the run, as on `main`, and since the parse now happens before the transaction nothing has been cleared. A file that parses with some bad rows is read as today (`rows_bad` counts them). There is one step, so one commit with its tests.

Tests (`tests/news/test_store.py`):
1. An `ok` file with one sighting; a wider alias set; a download whose bytes fail the MD5. The result is `bad_md5`; the `news_files` row is unchanged (status, `aliases_sha256`, `fetched_at`, counts); the sighting and its company match remain; `stale_files` still lists the file. Fails on `main`, passes on the branch.
2. The next ingest with good bytes under the wider set reads the file again and stores its new matches (the stale file is not stuck).
3. A file never read before whose download fails its MD5 is still recorded `bad_md5` with its stamp (behaviour kept; passes on both).

4. A download that passes its MD5 but is not a zip (`BadZipFile`), or a zip with two files (`ValueError`): the error is raised and the `ok` row and its rows are unchanged (passes on both; pins the guarantee after the reorder).

Exit: test 1 fails on `main` and passes on the branch; `python -m pytest -q`, `ruff check .` and `ruff format --check .` pass.

## Alternatives considered

- **Leave the clear and only keep the stamp.** The sightings would still be gone, and the file's row would claim a read that no longer has its rows.
- **Record `bad_md5` but keep the rows.** A stored `bad_md5` with sightings would break the #873 invariant (no file other than `ok` holds a sighting) and the coverage report's counts.
- **Retry the download inside `ingest_file`.** The HTTP downloader already retries with back-off (v0.4.1); a checksum failure after that is better left to the next run, like a network error.

## Files to change

- `domains/news/store.py`: `ingest_file` parses before it clears; the module docstring says so.
- `tests/news/test_store.py`: four tests (five cases).

## Product impact

None. No brief question, output, number, run, hash or stamp changes. The ingest's printed counts can show a `bad_md5` for a file whose stored row stays `ok`, only when a re-read under a new alias set gets a corrupt download.

## Results

- `test_a_corrupt_re_download_keeps_a_file_already_read` fails on `main` and passes on the branch; the other three new tests (`..._is_read_on_the_next_good_one`, `test_a_corrupt_first_download_is_still_recorded_bad_md5`, the two `..._wont_unpack_...` cases) pass on both, as they pin kept behaviour.
- Full suite: 4187 passed, 10 skipped; `ruff check .` and `ruff format --check .` clean.
- No data needed: the change is to ingest logic only, and with one alias set in the database no stored row can be re-read (dec.10 snapshot counts in the #873 design).

## Review

Design review dec.14.2026 (explainer and analyst; the professor was not asked, as no method or teaching claim changes; the product lead was not asked, as the product impact is none).

- **Analyst: accept with changes.** Confirmed the bug is only on the `GdeltError` path (`store.py:129-139`); every other error from `read_file` (`gdelt.py:175-177`) is raised inside `with conn:` and rolled back, checked in memory. Confirmed the kept row stays stale (old `aliases_sha256`), so `stale_files`, `rematch` and `_window_read` (`nodes.py:240`) still retry it, and `read_vintage` keeps the file in stored runs. Taken: catch only `GdeltError` (now stated in Step 0) and test 4. Not taken: a `_window_read` check in test 1, since `stale_files` asserts the same field (`aliases_sha256`) without the orchestration setup. Filed as backlog: a recorded status for a GDELT file that passes its MD5 but will not unpack, instead of stopping a whole window.
- **Explainer:** restated the design correctly. Taken: how `rebuild` detects the change, what the #873 rule is, why the clear commits, that only one step exists, how a file with bad rows is handled, and the test names (Results). Not taken: re-defining `stale_files` and the coverage report; they are named by file and defined in the #873 and #871 designs.

Gatekeeper (PR #880): GO. `ruff` clean, `tests/news` 100 passed; the bug test fails against `main`'s `store.py` in a temporary worktree. Nit taken: the test count in *Files to change*.
