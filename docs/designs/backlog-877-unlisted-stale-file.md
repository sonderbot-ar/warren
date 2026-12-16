# Backlog #877: a news file read under an old name list, whose slot GDELT no longer lists

Status: design (dec.16.2026). Branch `backlog-877-unlisted-stale-file`. From the #873 design review (analyst). Low priority: today the database holds one alias set, so no file is stale.

## Problem

A news file is read once per alias set (the list of company names, `domains/news/aliases.csv`, hashed as `aliases_sha256`). When the list changes, every file read under the old list is *stale*: `rematch` reads it again, and an event run's window counts only files read under the current list.

Since #873, a 15-minute slot that the GDELT master list no longer names keeps a file already read (`ok`) and reports `skipped` (`store.record_missing_slot`, `domains/news/store.py:171-186`), so older runs' sightings are not lost. If that file is stale, two things break:

1. `rematch` crashes: it looks the file up in the master list (`master[url]`, `domains/news/__main__.py:72`) and raises `KeyError`. Every other stale file in the same run is left unread too.
2. The window is never read. `_window_read` (`domains/orchestration/nodes.py:231-246`) counts a slot only when its file is `ok` or `missing` under the current list. Online, `ingest_window` skips the slot every time (it is not in the master list), so the window stays unread on every run; offline, `fetch_news` raises `PipelineError` every time (`nodes.py:262-267`).

## Plan

**Step 0. This doc and its review.** Explainer and analyst. Exit: review recorded below.

**Step 1. Read a stale, unlisted file again from its own stored checksum (`domains/news/store.py`, `domains/news/__main__.py`).**

1. `stored_entry(conn, url) -> MasterEntry | None`: for an `ok` row, a `MasterEntry` built from the row's own `md5` (the master list's checksum when the file was first read) and size 0 (no check reads the size; `gdelt.check_md5` reads only the MD5). `None` for any other row. The file's URL is fixed by its slot (`FILE_URL`), so it can be downloaded without the master list.
2. `ingest_window`: for each slot the master list lacks, if the stored row is `ok` and stale, it calls `ingest_file` with `stored_entry` and the window's downloader, instead of `record_missing_slot`. Every rule of `ingest_file` holds: the bytes must match the stored MD5 before anything is cleared (#876); a download that fails, a bad checksum, a broken zip or a file gone from the server keeps the old rows and stamp (#879). An `ok` row that is current is `skipped` as now; a non-`ok` row becomes `missing` as now.
3. `rematch`: `master.get(url)` or else `stored_entry(conn, url)`, so a stale file the list no longer names is read the same way and no `KeyError` stops the rest.

Tests (`tests/news/test_store.py`, `tests/news/test_report.py`): a stale `ok` file whose slot the list lacks is read again under the new list through `ingest_window` (new sightings, new list, new stamp) when the server still has the same bytes; through `rematch` too, with a second stale file in the list also read; the server's bytes failing the stored MD5, a gone file and a failed download each keep the old rows and stamp; a current `ok` file is still `skipped` without a download; the #873 test unchanged.

Exit: the `KeyError` and the always-unread window are gone whenever GDELT still serves the file.

**Step 2. A stale file GDELT no longer serves at all (migration 0029, `store.py`, `nodes.py`).**

If the server answers that the file is gone (`FileGone`, a 404) under the current list, the file can never be read again. Then the slot is counted as read, with the rows it holds, and the run says so.

1. Migration `0029_news_file_gone.sql`: a new table `news_files_gone (file_url TEXT NOT NULL REFERENCES news_files (file_url), aliases_sha256 TEXT NOT NULL, checked_at TEXT NOT NULL, PRIMARY KEY (file_url, aliases_sha256))`. A new table only; no existing row changes.
2. When Step 1's read of a stale, unlisted file ends `missing` (gone from the server) and the row is still `ok`, `ingest_window` and `rematch` insert a row for the current list (`INSERT OR IGNORE`, so the first check's time stands). A fetch error or a bad checksum records nothing: those may pass later.
3. `_window_read` counts such a slot as read. `fetch_news`'s `news_files` counts gain `ok_older_names`: slots in the window read under an older list and gone from GDELT (absent when 0). The pipeline report prints it with the other counts (`domains/orchestration/report.py:183`). Its effect: an article in that slot about a company only the new list names is not seen; articles about companies the old list named are kept.
4. `stale_files` still lists the file, so `rematch` tries again later; a file that comes back is read normally and its `news_files_gone` row stays as a record.

Tests: migration 0029 applies to a built version-28 database and keeps every row; a gone stale file gets one `news_files_gone` row, a fetch error or bad checksum none; `_window_read` and an offline `fetch_news` accept the window and count `ok_older_names: 1`; a window with an unchecked stale file still fails offline; the report line.

Exit: an offline run no longer fails forever on a slot GDELT dropped, and says what it read instead.

## Alternatives considered

- **Re-match from stored rows.** Warren keeps only the rows that matched a company under the old list (`store_records`), so an article about a newly named company was never stored. Not possible without the file.
- **Count every stale unlisted file as read, with no download.** Simpler, but it would accept a slot whose file GDELT still serves and that could be read properly. Step 1 reads it; only a file proven gone is accepted.
- **A new `news_files.status` value.** Needs the table rebuilt for its CHECK (as 0011 and 0028 did) and would overwrite the `ok` status that older vintages read. A side table changes no row.

## Files to change

`domains/news/store.py`, `domains/news/__main__.py`, `domains/orchestration/nodes.py`, `domains/orchestration/report.py`, `shared_kernel/migrations/0029_news_file_gone.sql`, `tests/news/test_store.py`, `tests/news/test_report.py`, `tests/orchestration/test_nodes.py`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.

## Product impact

None. No call, field, code, text or number the app reads changes. The pipeline report gains a count that appears only when a slot was accepted under an older list (never today).
