# Backlog #831: migration test follow-ups (an orphan market row, shared helpers, foreign keys on)

Status: in progress (dec.12.2026). Branch `backlog-831-migration-helpers`. From the gatekeeper's review of PR #830 (backlog #8, `docs/designs/backlog-8-migration-0006.md`).

## Problem

Three small gaps the #830 gatekeeper named, none blocking:

1. **An orphan market row before 0006.** The v5 `prices` and `yields` tables already refer to `market_fetches`, so a real database never held a row naming a download that does not exist. But SQLite only enforces that while foreign keys are on, and they are per connection, so a v5 file written by a connection with them off could hold one. Migration 0006 copies both tables with foreign keys on (it does not start with `-- foreign_keys: off`), so the copy should be refused and the whole migration rolled back. No test pins that, so a later change to the runner (for instance running every migration with keys off) could start copying orphans silently.
2. **Shared helpers.** `test_migration_0006.py`, `test_migration_0008.py` and `test_migration_0019.py` each carry the same `_dir` (a folder holding a copy of the migrations up to a version); 0006 and 0008 also carry the same `_tables`, `_schema` and `_rows`. A fix to one copy would not reach the others.
3. **Foreign keys still on after 0006.** Nothing checks that the connection still enforces foreign keys after the runner applies 0006.

## Plan

**Step 0. This doc and its review.** Explainer only: tests only, no number, method or output changes, as for #8, #34 and #807. Exit: review recorded below.

**Step 1. Shared helpers.** New module `tests/shared_kernel/migration_helpers.py` with `migrations_upto(tmp_path, name, keep)` (the old `_dir`), `tables(conn)`, `schema(conn)` and `rows(conn, table)`, moved unchanged. `test_migration_0006.py`, `test_migration_0008.py` and `test_migration_0019.py` import them and drop their copies; no assertion in them changes. The other migration tests build their folders inline in a loop of three lines and are left as they are (moving them changes nothing they check). Exit: the three files pass unchanged in what they assert; full suite green.

**Step 2. Orphan rows and foreign keys.** In `test_migration_0006.py`:

1. The existing test also asserts `PRAGMA foreign_keys` is 1 on the connection after 0006 is applied, and again after today's head.
2. A new test: apply 0001–0005, fill the same v5 rows, then with foreign keys switched off add one price row naming download 99 (none exists), commit, switch them back on. Applying 0006 raises `sqlite3.IntegrityError` naming the foreign key; the database is still at version 5, `prices` and `yields` hold exactly their v5 rows (the orphan included) under the old key, no `prices_new` or `yields_new` is left, and foreign keys are on. The same for an orphan yield row (parametrised).

Exit: both tests pass; the orphan test fails if 0006 is changed to start with `-- foreign_keys: off` (the runner's own check then refuses too, so the throwaway edit instead drops the `REFERENCES` clause from `prices_new` or `yields_new`; checked by hand, reported in Results, not committed). `pytest -q`, `ruff check .`, `ruff format --check .` green.

No data step: no code under `domains/`, `shared_kernel/` or `webapp/` changes, so no stored number can change.

## Alternatives considered

- **Make 0006 drop orphans.** That would change a merged migration's behaviour for a case no real database reached; refusing loudly is the safer rule, and the test only pins it.
- **A pytest fixture instead of a module.** The helpers take arguments (a folder name, a version filter, a table), so plain functions read more simply; `conftest.py` stays for fixtures.
- **Move every migration test's inline folder loop too.** Larger diff for no new check; left for when one of those files is next touched.

## Files to change

- `tests/shared_kernel/migration_helpers.py` (new)
- `tests/shared_kernel/test_migration_0006.py`, `test_migration_0008.py`, `test_migration_0019.py`
- this doc, then `docs/versions.md`, `docs/team-sync.md` and the issue on merge

## Product impact

None. Tests only; no call, field, code, text or number the app reads changes.

## Design review

(pending)

## Results

(pending)
