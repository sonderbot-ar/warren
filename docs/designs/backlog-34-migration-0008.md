# Backlog #34: a migration test for 0008 that starts from a v7 database

Status: merged (dec.11.2026) as v0.10.128, PR #823, merge `aed392b`. Branch `backlog-34-migration-0008`. From the gatekeeper's review of PR #30 (M4).

## Problem

Migration 0008 (`shared_kernel/migrations/0008_shocks.sql`) adds the four Monte Carlo tables: `shocks`, `simulations`, `simulation_shocks` and `simulation_outputs`. Its only test, `tests/analysis/test_montecarlo.py::test_migration_applies_to_an_existing_database`, starts from an empty file and applies every migration at once, so it never shows that 0008 leaves a database that already holds runs as it was. Most migrations that change existing tables have a test that starts from the version before with rows in it (`tests/shared_kernel/test_migration_0014.py` and `0017` to `0025`); 0008 is the one the M4 gatekeeper asked for and never got. Backlog #74 (v0.5.7) covers a stored simulation upgraded across 0012, which starts at v11, not v7.

## Plan

**Step 0. This doc and its review.** Explainer only: tests only, no number, method or output changes, as for earlier test-only items (#807, #776, #757). Exit: review recorded below.

**Step 1. The test.** New file `tests/shared_kernel/test_migration_0008.py`, in the pattern of `test_migration_0019.py` (a folder holding a copy of migrations up to a version):

1. Apply 0001–0007 to a fresh file. Insert a company, an ingest run, a baseline run with two assumptions (one with a NULL value, as a method choice is stored) and two outputs, an evaluation case, batch and result row on that run. Commit.
2. Record every table's rows (all columns, ordered) and the stored `CREATE` text of every table and index.
3. Apply a folder holding 0001–0008: it returns `[8]`, `current_schema_version` is 8.
4. Every table that existed before has the same `CREATE` text and the same rows; the only new tables are the four of 0008, all empty; `PRAGMA foreign_key_check` is empty; `PRAGMA integrity_check` is `ok`.
5. A shock and a simulation on the stored run can be written and read back, with the run unchanged; a shock on a run that does not exist is refused (foreign key), and so is one whose p10 is above its p50 (the table's own check).
6. Applying the folder again does nothing (`[]`).
7. Applying every later migration from there (to today's head) still leaves the run's own rows, its assumptions and outputs, and the evaluation row unchanged, and `foreign_key_check` empty. Later migrations rebuild some tables (for example 0027), so the check compares the rows of step 1, not the whole tables.

The old empty-file test stays as it is (no test is removed or weakened). Exit: the new test passes; it fails if 0008 is edited to change an existing table (checked by hand with a throwaway migration that adds a column to `runs`, and one that deletes `assumptions` rows, both reported in Results); `pytest -q`, `ruff check .`, `ruff format --check .` green.

No data step: no code under `domains/`, `shared_kernel/` or `webapp/` changes, so no stored number can change.

## Alternatives considered

- **Extend the existing test in `test_montecarlo.py`.** The migration tests have lived under `tests/shared_kernel/` since 0014; one file per migration keeps them findable. The old test still checks the empty-file path, which a new install takes.
- **Build the v7 rows with the real engine (`run_baseline`).** Today's engine writes today's schema, so its rows would need copying back into a v7 table set (the #74 test's approach); hand-written rows on the v7 schema are simpler and test the same thing, since 0008 only adds tables.

## Files to change

- `tests/shared_kernel/test_migration_0008.py` (new)
- this doc, then `docs/versions.md`, `docs/team-sync.md` and the issue on merge

## Product impact

None. Tests only; no call, field, code, text or number the app reads changes.

## Design review

dec.11.2026, explainer (read only). Restated the plan correctly. Eleven guesses, answered here: the claim that every migration since 0014 has its own test was wrong and is corrected above; the rows follow the v7 tables' required columns (`0005_runs.sql`, `0007_evaluation.sql`; the NULL assumption is a method choice, `erp_method`), and the shock and simulation rows fill every NOT NULL column of `0008_shocks.sql` (`low`, `base`, `high` are the p10, p50, p90); the test reuses the `db_path` fixture and its own copy of the folder helper; rows are compared as whole tables sorted by every column (`SELECT * ... ORDER BY 1, 2, ...`), and indexes with no stored text (SQLite's automatic ones) are compared by name; "today's head" is the repository's `MIGRATIONS_DIR`, and after it only the step-1 rows are compared, read by key; the two bad migrations are run by hand and not committed, and "fails" means the new test fails; the issue closed on merge is #34. #807, #776 and #757 are design docs in `docs/designs/`; #74 is `docs/designs/backlog-74-*.md` and v0.5.7 in `docs/versions.md`.

## Results

dec.11.2026. `tests/shared_kernel/test_migration_0008.py`, one test: a v7 database with a run, its assumptions (one a choice with no value), its outputs and an evaluation row upgrades to 8 with every earlier table's text and rows unchanged, the four new tables empty, foreign keys and integrity clean; a shock, a simulation, its shock link and an output on the stored run write and read back; a shock on a missing run and one with p10 above p50 are refused; a second apply does nothing; the run's rows are unchanged at today's head. Three throwaway changes to 0008, run by hand and not committed, each fail the test: a column added to `runs` (schema text differs), the choice row deleted from `assumptions`, and one cent added to every output. Full suite: 4,034 passed, 10 skipped; `ruff check .` and `ruff format --check .` clean. No code under `domains/`, `shared_kernel/` or `webapp/` changes, so no stored number can change.

## PR review

dec.11.2026. Gatekeeper GO on PR #823 (33 passed in the two migration files, ruff clean; no existing test changed). Its mutations of 0008: a changed output, a cleared run note, a dropped CHECK and a dropped foreign key all failed the test; a new index on an old table passed. Taken in the PR, not filed: every new schema object must belong to one of the four new tables (a new index or trigger on `assumptions` or `runs` now fails the test, both checked by hand), and the upgrade to today's head must reach the highest migration in the folder. Third note (record the version on merge) is the merge step.
