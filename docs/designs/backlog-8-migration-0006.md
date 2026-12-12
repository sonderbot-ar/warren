# Backlog #8: a migration test for 0006 (market history)

Status: merged (dec.12.2026) as v0.10.131, PR #830, merge `049ba5b`. Branch `backlog-8-migration-0006`. From the M2.1 gatekeeper's review (PR #7).

## Problem

Migration 0006 (`shared_kernel/migrations/0006_market_history.sql`) is the first one that rebuilds tables holding data: it copies `prices` and `yields` into new tables whose primary key adds `fetch_id` (`(ticker, fetch_id, date)` and `(series, fetch_id, date)`), drops the old ones and renames the new ones. Before it, a refresh replaced a symbol's rows; after it, every download is kept, so a run built from an older download can still be rebuilt. No test starts from a v5 database with prices and yields in it, so nothing shows that the copy keeps every row and column (a NULL volume, a split ratio), that the new key takes effect, or that the table's checks and foreign key survive the rebuild. The gatekeeper of PR #7 asked for one, modelled on the tests for 0002 and 0003.

## Plan

**Step 0. This doc and its review.** Explainer only: tests only, no number, method or output changes, as for #34, #807 and #776. Exit: review recorded below.

**Step 1. The test.** New file `tests/shared_kernel/test_migration_0006.py`, in the pattern of `test_migration_0008.py` (a folder holding a copy of the migrations up to a version):

1. Apply 0001–0005 to a fresh file. Insert a Yahoo fetch for a ticker and one for the index, and a FRED fetch for the 10-year yield; price rows with a NULL volume, a NULL split ratio and one with a 4-for-1 split; yield rows; and a run that names the three fetches by hash. Commit. On v5 a second row for the same ticker and date from a newer fetch is refused (the old key), which is what 0006 is for.
2. Record every table's rows (all columns, sorted by every column) and the stored `CREATE` text of every table and index.
3. Apply a folder holding 0001–0006: it returns `[6]`, `current_schema_version` is 6.
4. `prices` and `yields` hold exactly the rows they held, column for column; no `prices_new` or `yields_new` is left; every other table has the same text and the same rows, and no table is added or lost. The primary key of each is now `(ticker, fetch_id, date)` and `(series, fetch_id, date)` (read with `PRAGMA table_info`'s `pk` column). `PRAGMA foreign_key_check` is empty and `PRAGMA integrity_check` is `ok`.
5. The new key takes effect: a second fetch's row for the same ticker and date (a revised close) and for the same series and date is accepted, and a repeat of the same fetch, ticker and date is refused. The rebuilt tables keep their rules: a split ratio of zero is refused (CHECK), and a row naming a fetch that does not exist is refused (foreign key).
6. Applying the folder again does nothing (`[]`).
7. On to today's head (every migration in the repository): the step-1 rows are unchanged, and Warren's own readers see both downloads: `raw_close` and `risk_free_rate` read the newer fetch, and inside `pin_fetches` the older one, the run's own.

No test is removed or weakened. Exit: the new test passes; it fails if 0006 is edited to lose a row, a column's value or the new key (checked by hand with throwaway edits, reported in Results, not committed); `pytest -q`, `ruff check .`, `ruff format --check .` green.

No data step: no code under `domains/`, `shared_kernel/` or `webapp/` changes, so no stored number can change.

## Alternatives considered

- **Test 0006 inside `tests/market/`.** The migration tests live in `tests/shared_kernel/`, one file per migration; step 7 calls the market readers from there, as the 0008 test reads runs.
- **Copy rows from the real snapshot.** Hand-written rows on the v5 schema test the same thing (0006 copies columns, it does not compute) and keep the test small and offline.

## Files to change

- `tests/shared_kernel/test_migration_0006.py` (new)
- this doc, then `docs/versions.md`, `docs/team-sync.md` and the issue on merge

## Product impact

None. Tests only; no call, field, code, text or number the app reads changes.

## Design review

dec.12.2026, explainer (read only, from the doc alone). Restated the plan correctly. Eighteen guesses, answered here: v5's `prices` and `yields` already have `fetch_id` (`0004_market.sql`), so 0006 changes only the key and the copy keeps every column as it was; the run holds the fetch hashes in `price_fetch_sha256`, `index_fetch_sha256` and `yield_fetch_sha256` (`0005_runs.sql`); the tickers are a test company `TST` and the index `^GSPC`, the series `DGS10`; schema text, row comparison and the migrations folder copy follow `test_migration_0008.py` (rows sorted by every column; automatic indexes compared by name, and after the rename SQLite names them `sqlite_autoindex_prices_1` and `sqlite_autoindex_yields_1`); no table has a foreign key to `prices` or `yields`; key order matters and is read from `PRAGMA table_info`'s `pk` position; `get_db_connection` turns foreign keys on, and 0006 runs with them on (it does not start with the `foreign_keys: off` line); the split ratio's CHECK is `IS NULL OR > 0`, so zero is the refused value; "refused" is `sqlite3.IntegrityError`; `[]` means no migration applied; "today's head" is every file in `MIGRATIONS_DIR`, and none after 0006 touches `prices` or `yields`; the readers are `domains/market/prices.py::raw_close`, `domains/market/yields.py::risk_free_rate` and `domains/market/store.py::pin_fetches`, and the newer fetch wins because `latest_fetch` takes the highest `fetch_id`; #34, #807 and #776 are earlier test-only items in `docs/designs/`; the throwaway edits are listed in Results; no fixture changes (the `db_path` fixture is reused).

## Results

dec.12.2026. `tests/shared_kernel/test_migration_0006.py`, one test: a v5 database with three downloads (a company's prices, the index's, the 10-year yield), four price rows (one with no volume, one with a 4-for-1 split), two yields and a run naming the downloads refuses a newer download's row for a day it already holds; after 0006 every table holds exactly its rows, the two rebuilt tables are keyed `(ticker, fetch_id, date)` and `(series, fetch_id, date)` with their check and foreign key, nothing is left behind, and foreign keys and integrity are clean; a newer download of the same day now sits beside the old one, a repeat is refused, as are a zero split ratio and an unknown download; a second apply does nothing; at today's head `raw_close` and `risk_free_rate` read the newer download, and the run's own when pinned. Five throwaway edits to 0006, run by hand and not committed, each fail the test: a row with no volume left out of the copy, `adj_close` copied into `close`, the old key kept, a yield copied plus 0.01, and the foreign key dropped from `prices`. Full suite: 4,041 passed, 10 skipped; `ruff check .` and `ruff format --check .` clean. No code under `domains/`, `shared_kernel/` or `webapp/` changes, so no stored number can change.

## PR review

dec.12.2026. Gatekeeper GO on PR #830 (the new test passes, full suite 4,041 passed, ruff clean; only the test and this doc change). Its own five breaks of 0006 (the CHECK dropped, split ratios copied as NULL, a yield row lost, the old yields key kept, the prices key reordered to `(ticker, date, fetch_id)`) each failed the test. Ideas filed as #831: an orphan market row before 0006, shared helpers for the migration tests, foreign keys still on after 0006.
