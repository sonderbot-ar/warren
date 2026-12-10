# Backlog #785 item 5 part 2c: the scaled range as a stored pool, checked by `ranges reproduce`

Issue: https://github.com/sonderbot-ar/warren/issues/785 · Branch `backlog-785-scaled-stored` · Follows v0.10.121 (`docs/designs/backlog-785-scaled-track-record.md`, part 2b).

Status: In progress (dec.10.2026). Design written and reviewed; build not started.

## Problem

The scaled range (#125: every company's past misses resized to the target company's typical miss) is now on any run (v0.10.117) and in the track record (v0.10.121), but only in memory. M9's stored builds (`range_builds`, `range_results`) hold the `pooled` and `own` pools; `ranges reproduce` rebuilds them to the cent from the stored misses and seeds. The scaled rows the evaluation reports read (`ranges scaled-test`, `scaled_ranges.scaled_rolling_rows`) are rebuilt on every call from a build's misses and are never stored, so no command checks them against a stored copy, and a later change to the scaling code could move the measured results of v0.10.113–v0.10.121 without any check failing. Item 5 asked for a stored pool, "range_results, reproduce".

## The rule

Nothing new is measured, tuned or shown. The method is v0.10.113's (`scaled_ranges.subject_rows`), unchanged.

1. **What is stored.** A new range build stores a third pool, `scaled`, beside `pooled` and `own`: one row per baseline subject (every origin and, with a batch, every case's `baseline` variant), horizon and item, exactly `scaled_ranges.subject_rows(subject, pairs, n)` with the build's misses and sample count. The seed is the one the method already uses, `range_seed("<subject_id>:baseline", "scaled")`. Shocked variants get no scaled row (the scaled method is baseline-only, v0.10.113).
2. **No fallback is stored.** A row whose company has no scale yet is stored as the method gives it: `status` `no_history`, no p10/p50/p90, `n_errors` the rescaled pairs (0 without a target scale). The pooled band standing in (v0.10.117's `fallback`) is a reading rule of the two screens, built from the stored `pooled` row of the same subject; storing it twice would give one number two homes.
3. **The scale beside each row.** Four new nullable columns on `range_results`: `scale` (the target's typical miss after the floor), `scale_raw` (before the floor), `scale_pairs`, `scale_quarters` (the pairs and distinct quarters behind it), and `left_out` (known pairs whose own company had no scale). `NULL` on `pooled` and `own` rows. They let a report say why a row is narrow (Walmart's floor, #785 item 3) without recomputing.
4. **Migration 0027.** SQLite cannot widen a `CHECK`, so `range_results` is rebuilt with `pool IN ('pooled', 'own', 'scaled')` and the five columns, every stored row copied unchanged (the new columns `NULL`), the primary key kept. Tested from a database at 0026 holding a build: same rows, same values, and the old build still reproduces.
5. **Old builds stay as they were.** `range_builds.notes` gains `"pools": ["pooled", "own", "scaled"]` on new builds. A build whose notes have no `pools` key is an M9 build of two pools; `reproduce_build` rebuilds only the pools its notes name, so every build stored before this change reproduces exactly as today (no "range rows differ" for missing scaled rows).
6. **Reproduce.** `ranges reproduce --build B` rebuilds the scaled rows with the build's misses and seed and compares every column, the five new ones included (money to the cent, counts exactly, `scale` and `scale_raw` to 1e-9), with the same `MISMATCH` lines and exit codes.
7. **The reports.** The M9 report (`ranges_report.render`) keeps its two-pool tables exactly: every place that reads `range_results` without naming a pool is checked to filter `pooled`/`own` (`rolling(rows, pool)`, the warm-up table, the cases' table). `ranges scaled-test` keeps computing in memory, and gains one line: when the build stores the scaled pool, "stored scaled rows: N, equal to these: yes/no" (every key, p10/p50/p90 to the cent), so the report says whether the numbers it prints are the stored ones.
8. **Opt-out for speed only.** `ranges build --no-scaled` builds M9's two pools alone (notes `pools` names two), for a quick rebuild; the default stores all three.

## Plan

**Step 0. This doc.**

**Step 1. Migration 0027 and the scaled rows in a build.**
- `shared_kernel/migrations/0027_range_scaled.sql`; `RESULT_COLUMNS` gains the five columns; `ranges.build_rows(..., pools=...)` adds the scaled rows; `run_build` records `pools` in the notes; the CLI flag.
- Tests: the migration from 0026 with a stored two-pool build (rows and values unchanged, `pool` accepts `scaled` and refuses anything else); a build's scaled rows equal `scaled_ranges.subject_rows` row for row, seed included; pooled and own rows are the same with and without the scaled pool (byte for byte through the golden-style comparison of a build's rows); a shocked variant has no scaled row; `--no-scaled` stores two pools and says so in the notes.
- Exit: on the test database a new build holds three pools, and its pooled and own rows equal a two-pool build's.

**Step 2. Reproduce the scaled pool.**
- `reproduce_build` reads `pools` from the notes (default the two M9 pools) and compares the new columns.
- Tests: a three-pool build reproduces; a stored scaled p90 moved by one cent, a changed `scale`, a deleted scaled row, and an extra scaled row on a two-pool build are each a mismatch; a two-pool build made before the migration reproduces with no scaled rows expected.
- Exit: the four mutations fail; old builds pass.

**Step 3. The reports.**
- M9 report unchanged on a three-pool build (its text equals the two-pool build's, by test); `ranges scaled-test` prints the stored-rows line.
- Exit: both by test.

**Step 4. Real data.**
- Restore the dec.08 snapshot; `ranges build` (as of the snapshot's actuals date) with all three pools; `ranges reproduce` on it; `ranges reproduce` on the newest stored two-pool build (must pass unchanged); `ranges scaled-test --build` on the new build says the stored rows equal the computed ones, and its coverage table equals the dec.08 results of v0.10.113–v0.10.117 where the misses are the same. Save a snapshot.
- Exit: both reproduce checks print OK; times recorded.

## Alternatives considered

- **A separate table for scaled rows** (`range_scaled_results`). Avoids rebuilding `range_results`, but every reader would join two tables for one concept, and `reproduce_build` would compare two shapes. Rejected: one table, one key, one reproduce loop.
- **Store the fallback band as the scaled row** (what the screens show). The same band would then live under two pools, and the scaled method's own coverage could only be read by filtering a flag. Rejected (rule 2); the screens' reading rule stays in `run_ranges.merged_scaled_rows`.
- **Make the screens read the stored pool.** `run_ranges` and `track_record` build every range in memory for any date, which a stored build (one actuals date) cannot serve. Not changed, as in part 2b's *Alternatives*.
- **No opt-out flag.** Kept small: the scaled pool roughly doubles a build's range rows (baseline only), and a two-pool build is still what M9's report needs.

## Files to change

- New: `shared_kernel/migrations/0027_range_scaled.sql`, `tests/shared_kernel/test_migration_0027.py`, `tests/evaluation/test_ranges_scaled_stored.py`.
- `domains/evaluation/ranges.py` (`RESULT_COLUMNS`, `build_rows`, `run_build`, `reproduce_build`), `domains/evaluation/scaled_ranges.py` (`subject_rows` gains `run_id`, `seed` and the scale columns; the stored-rows line), `domains/evaluation/__main__.py` (`--no-scaled`), `domains/evaluation/ranges_report.py` (pool filters, if any reader lacks one).
- On merge: `docs/versions.md`, `docs/team-sync.md`, #785's comment.

## Product impact

None on the app's path: `run_ranges` and `track_record` do not read `range_results`, and no field, code or text they return changes (the frozen plain outputs of #807 hold that). No brief question is served, changed or broken. For the front-end team: the numbers behind "the scaled range held X% of the time" in the evaluation reports are now stored and checked to the cent, like M9's.

## Data

Step 4 needs the stored snapshot (`/mnt/project-files/warren-data/`); no download, no AI calls, no cost.

## Where the work stopped

dec.10.2026: design written; reviews next, then Step 1.
