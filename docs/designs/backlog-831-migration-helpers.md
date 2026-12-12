# Backlog #831: migration test follow-ups (an orphan market row, shared helpers, foreign keys on)

Status: merged (dec.12.2026) as v0.10.132, PR #833, merge `bd7eca4`. Branch `backlog-831-migration-helpers`. From the gatekeeper's review of PR #830 (backlog #8, `docs/designs/backlog-8-migration-0006.md`).

## Problem

Three small gaps the #830 gatekeeper named, none blocking:

1. **An orphan market row before 0006.** The v5 `prices` and `yields` tables already refer to `market_fetches`, so a real database never held a row naming a download that does not exist. But SQLite only enforces that while foreign keys are on, and they are per connection, so a v5 file written by a connection with them off could hold one. Migration 0006 copies both tables with foreign keys on (it does not start with `-- foreign_keys: off`), so the copy should be refused and the whole migration rolled back. No test pins that, so a later change to the runner (for instance running every migration with keys off) could start copying orphans silently.
2. **Shared helpers.** `test_migration_0006.py`, `test_migration_0008.py` and `test_migration_0019.py` each carry the same `_dir` (a folder holding a copy of the migrations up to a version); 0006 and 0008 also carry the same `_tables`, `_schema` and `_rows`. A fix to one copy would not reach the others.
3. **Foreign keys still on after 0006.** Nothing checks that the connection still enforces foreign keys after the runner applies 0006.

## Plan

**Step 0. This doc and its review.** Explainer only: tests only, no number, method or output changes, as for #8, #34 and #807. Exit: review recorded below.

**Step 1. Shared helpers.** New module `tests/shared_kernel/migration_helpers.py` with `migrations_upto(tmp_path, name, keep)` (the old `_dir`), `tables(conn)`, `schema(conn)` and `rows(conn, table)`, moved unchanged. `test_migration_0006.py`, `test_migration_0008.py` and `test_migration_0019.py` import them and drop their copies; `test_migration_0020.py` to `0023.py`, which borrowed `_dir` from the 0019 test, import `migrations_upto` instead; no assertion in any of them changes. The other migration tests build their folders inline in a loop of three lines and are left as they are (moving them changes nothing they check). Exit: the three files pass unchanged in what they assert; full suite green.

**Step 2. Orphan rows and foreign keys.** In `test_migration_0006.py`:

1. The existing test also asserts `PRAGMA foreign_keys` is 1 on the connection after 0006 is applied, and again after today's head.
2. A new test: apply 0001–0005, fill the same v5 rows, then with foreign keys switched off add one price row naming download 99 (none exists), commit, switch them back on. Applying 0006 raises `sqlite3.IntegrityError` naming the foreign key; the database is still at version 5, `prices` and `yields` hold exactly their v5 rows (the orphan included) under the old key, no `prices_new` or `yields_new` is left, and foreign keys are on. The same for an orphan yield row (parametrised).

Exit: both tests pass, and each fails when 0006 is broken by a throwaway edit (not committed, reported in Results): the `REFERENCES` clause dropped from `prices_new`, then from `yields_new`. A 0006 that started with `-- foreign_keys: off` would still be refused, by the runner's own `foreign_key_check`, but with a different message; the test matches SQLite's own "FOREIGN KEY" message, so it notices that change of path too. `pytest -q`, `ruff check .`, `ruff format --check .` green.

No data step: no code under `domains/`, `shared_kernel/` or `webapp/` changes, so no stored number can change.

## Alternatives considered

- **Make 0006 drop orphans.** That would change a merged migration's behaviour for a case no real database reached; refusing loudly is the safer rule, and the test only pins it.
- **A pytest fixture instead of a module.** The helpers take arguments (a folder name, a version filter, a table), so plain functions read more simply; `conftest.py` stays for fixtures.
- **Move every migration test's inline folder loop too.** Larger diff for no new check; left for when one of those files is next touched.

## Files to change

- `tests/shared_kernel/migration_helpers.py` (new)
- `tests/shared_kernel/test_migration_0006.py`, `test_migration_0008.py`, `test_migration_0019.py`, and the imports of `test_migration_0020.py` to `0023.py`
- this doc, then `docs/versions.md`, `docs/team-sync.md` and the issue on merge

## Product impact

None. Tests only; no call, field, code, text or number the app reads changes.

## Design review

dec.12.2026, explainer (read only, from the doc alone). Restated the plan correctly. Eleven guesses, answered here: "the same v5 rows" is `_fill_v5` in the 0006 test, with the orphan added after it; "today's head" is every migration in the repository at run time (`list_migrations()`), not a pinned number; the exit's throwaway edit was contradictory (a `-- foreign_keys: off` 0006 is still refused by the runner) and is rewritten above; both throwaway edits are run, each against both tests; "the old key" is the v5 primary key `(ticker, date)` and `(series, date)`, read with `PRAGMA table_info`; 0001–0005 and 0006 are applied with `apply_migrations` on a `migrations_upto` folder, keys are switched with `PRAGMA foreign_keys`, and "no `_new` table left" is the table set equal to v5's; the test is parametrised over one orphan price (download 99, a day after the stored ones) and one orphan yield; the three `_dir` copies were diffed and are identical, as are the 0006 and 0008 `_tables`, `_schema` and `_rows`; the module is imported as `tests.shared_kernel.migration_helpers`, as other tests import from `tests.*`; #8, #34 and #807 are earlier tests-only items in `docs/designs/`; on merge the issue is closed and the version is the next patch, v0.10.132.

## Results

dec.12.2026. `tests/shared_kernel/migration_helpers.py` holds the four helpers; seven migration test files use it and none keeps a copy. `test_migration_0006.py` now checks that foreign keys are on after 0006 and at today's head, and gains `test_0006_refuses_a_row_whose_download_does_not_exist` (price and yield): a v5 file holding a row that names download 99 makes 0006 fail on the foreign key, and the file is left exactly as it was (version 5, old keys, same schema text, same rows, no half-built table), with foreign keys on. Three throwaway edits to 0006, run by hand and not committed, each fail the new tests: `REFERENCES` dropped from `prices_new` (the price case and the existing test fail), from `yields_new` (the yield case and the existing test fail), and a `-- foreign_keys: off` first line (both cases fail: the runner still refuses, with its own message). Full suite: 4,043 passed, 10 skipped; `ruff check .` and `ruff format --check .` clean. No code under `domains/`, `shared_kernel/` or `webapp/` changes.

## PR review

dec.12.2026. Gatekeeper GO on PR #833 (shared-kernel tests 256 passed, full suite 4,043 passed, ruff clean; only tests and this doc change; no assertion weakened). Its own breaks of 0006 (`REFERENCES` dropped from `prices_new`, a `-- foreign_keys: off` first line) each failed the new tests. Not blocking: `test_migration_0019.py` and `test_migration_0023.py` hard-code the list of migrations still to apply, so each new migration edits them (filed as a backlog idea).
