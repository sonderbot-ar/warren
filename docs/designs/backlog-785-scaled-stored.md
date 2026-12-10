# Backlog #785 item 5 part 2c: the scaled range as a stored pool, checked by `ranges reproduce`

Issue: https://github.com/sonderbot-ar/warren/issues/785 · Branch `backlog-785-scaled-stored` · Follows v0.10.121 (`docs/designs/backlog-785-scaled-track-record.md`, part 2b).

Status: Done (dec.10.2026). Merged as v0.10.123 (PR #812, merge `72d2abd`); gatekeeper GO; CI green.

## Problem

The scaled range (#125: every company's past misses resized to the target company's typical miss) is now on any run (v0.10.117) and in the track record (v0.10.121), but only in memory. M9's stored builds (`range_builds`, `range_results`) hold the `pooled` and `own` pools; `ranges reproduce` rebuilds them to the cent from the stored misses and seeds. The scaled rows the evaluation reports read (`ranges scaled-test`, `scaled_ranges.scaled_rolling_rows`) are rebuilt on every call from a build's misses and are never stored, so no command checks them against a stored copy, and a later change to the scaling code could move the measured results of v0.10.113–v0.10.121 without any check failing. Item 5 asked for a stored pool, "range_results, reproduce".

## The rule

Nothing new is measured, tuned or shown. The method is v0.10.113's (`scaled_ranges.subject_rows`), unchanged.

1. **What is stored.** A new range build stores a third pool, `scaled`, beside `pooled` and `own`: one row per baseline subject (the same subjects M9 stores: every origin with status `ok`, `ranges.origin_subjects`, and with a batch every case's `baseline` variant, `ranges.case_subjects`), horizon and item. The numbers are `scaled_ranges.subject_rows(subject, pairs, n, "scaled")`, unchanged, with the build's misses and sample count; a new `scaled_ranges.stored_rows` wraps it and flattens each row for the table (adds `run_id` and `seed`, turns the in-memory `Scale` object into the columns of rule 3, drops `tail`), so `subject_rows` and everything that reads it (`_diagnostics`, `standardised`, `run_ranges.merged_scaled_rows`) keep the shape they have today. The seed is the one the method already uses, `range_seed("<subject_id>:baseline", "scaled")` (`scaled_ranges.py:147`); #785's information-only line without changes of basis (`scaled_no_basis`) is not stored. Shocked variants get no scaled row (the scaled method is baseline-only, v0.10.113).
2. **No fallback is stored.** A row whose company has no scale yet is stored as the method gives it: `status` `no_history`, no p10/p50/p90, `n_errors` the rescaled pairs (0 without a target scale). As in M9, a quarter with a band but no actual yet (a case's later quarter) is `missing`. The pooled band standing in (v0.10.117's `fallback`) is a reading rule of the two screens, built from the stored `pooled` row of the same subject; storing it twice would give one number two homes.
3. **The scale beside each row.** Five new nullable columns on `range_results`: `scale` (the target's typical miss for the row's item: the median absolute miss of its own known pairs at that horizon, floored at 0.01 log points of revenue or 0.5 margin points of EBIT, `scaled_ranges.FLOOR`), `scale_raw` (before the floor), `scale_pairs`, `scale_quarters` (its own pairs and distinct quarters behind it), and `left_out` (known pairs, of any company, left out because their own company had no scale). `NULL` on `pooled` and `own` rows; on a scaled row with no target scale the four scale columns are `NULL` and `left_out` is 0. `n_quarters` on a scaled row is stored as the method computes it today: the distinct (company, quarter) pairs among all known misses, left-out ones included (`scaled_ranges.py:123`), so it can exceed what `n_errors` covers; said in the column comment. They let a report say why a row is narrow (Walmart's floor, #785 item 3) without recomputing.
4. **Migration 0027** (the head is 0026). SQLite cannot widen a `CHECK` (0017's `pool IN ('pooled', 'own')`), so `range_results` is rebuilt the way 0016 rebuilt `eval_results`, with the `-- foreign_keys: off` marker (`shared_kernel/database.py`; no table references `range_results`), with `pool IN ('pooled', 'own', 'scaled')` and the five columns, every stored row copied unchanged (the new columns `NULL`), the primary key kept. Tested from a database at 0026 holding a build: same rows, same values, and the old build still reproduces.
5. **Old builds stay as they were.** `range_builds.notes` gains `"pools": ["pooled", "own", "scaled"]` on new builds. A new tuple `ranges.STORED_POOLS = ("pooled", "own", "scaled")`; `ranges.POOLS` stays the two M9 pools, so the M9 report, `known()` and the screens' pool lists do not change. A build whose notes have no `pools` key is an M9 build of two pools; notes naming a pool outside `STORED_POOLS` are refused as a mismatch; `reproduce_build` rebuilds only the pools its notes name, so every build stored before this change reproduces exactly as today (no "range rows differ" for missing scaled rows).
6. **Reproduce.** `ranges reproduce --build B` rebuilds the scaled rows with the build's misses and seed and compares every column, the five new ones included: money to the cent as today, `scale` and `scale_raw` to 1e-9 (`RATIO`; the default `MONEY` tolerance of 0.005 would check almost nothing on a scale near 0.01), `scale_pairs`, `scale_quarters` and `left_out` exactly. Each difference is a `MISMATCH <key> <column>: stored …, now …` line as today, and the command exits 1 on any.
7. **The reports.** The M9 report (`ranges_report.render`) keeps its two-pool tables exactly: the analyst checked every reader filters by pool (`ranges_report.py` `rolling` :167, warm-up :300, cases :319; `widths` keyed by pool :142), and a test pins the M9 report text of a three-pool build to the two-pool build's. `ranges scaled-test` keeps computing in memory, and gains one line: when the build stores the scaled pool, "stored scaled rows: N, equal to these: yes/no", comparing the same subset the report uses (origins dated 2021-01-01 or later, `scaled_rolling_rows`, plain `scaled` only), every key, p10/p50/p90 to the cent, so the report says whether the numbers it prints are the stored ones.
8. **Opt-out for speed only.** `ranges test --no-scaled` (the command that makes a build) builds M9's two pools alone (notes `pools` names two), for a quick rebuild; the default stores all three.

## Plan

**Step 0. This doc.**

**Step 1. Migration 0027 and the scaled rows in a build.**
- `shared_kernel/migrations/0027_range_scaled.sql`; `RESULT_COLUMNS` gains the five columns; `ranges.build_rows(..., pools=...)` adds the scaled rows; `run_build` records `pools` in the notes; the CLI flag.
- Tests: `stored_rows` leaves `subject_rows` and `merged_scaled_rows` unchanged (the #807 frozen outputs, and a scaled `run_ranges` row's keys); the migration from 0026 with a stored two-pool build (rows and values unchanged, `pool` accepts `scaled` and refuses anything else); a build's scaled rows equal `scaled_ranges.subject_rows` row for row, seed included; pooled and own rows are the same with and without the scaled pool (byte for byte through the golden-style comparison of a build's rows); a shocked variant has no scaled row; `--no-scaled` stores two pools and says so in the notes.
- Exit: on the test database a new build holds three pools, and its pooled and own rows equal a two-pool build's.

**Step 2. Reproduce the scaled pool.**
- `reproduce_build` reads `pools` from the notes (default the two M9 pools) and compares the new columns.
- Tests: a three-pool build reproduces; a stored scaled p90 moved by one cent, `scale` moved by 1e-6 (below the money tolerance, so the `RATIO` check is proven), `left_out` off by one, a deleted scaled row, and an extra scaled row on a two-pool build are each a mismatch; a two-pool build made before the migration reproduces with no scaled rows expected.
- Exit: the four mutations fail; old builds pass.

**Step 3. The reports.**
- M9 report unchanged on a three-pool build (its text equals the two-pool build's, by test); `ranges scaled-test` prints the stored-rows line.
- Exit: both by test.

**Step 4. Real data.**
- Restore the newest snapshot in `/mnt/project-files/warren-data/` (dec.08.2026); `ranges test` (as of the snapshot's actuals date) with all three pools; `ranges reproduce` on it; `ranges reproduce` on the newest stored two-pool build (must pass unchanged); `ranges scaled-test --build` on the new build says the stored rows equal the computed ones, and its coverage table is the same as on the build it replaces when the misses are the same (`errors_sha256` equal). Save a snapshot.
- Exit: both reproduce checks print OK; build and reproduce times recorded in *Results* here.

## Results (dec.10.2026, on the dec.08 snapshot)

- **The build.** `ranges test --batch eval_2026-11-25_1` (the batch of the newest stored build) made `ranges_2026-12-10_1` in 9 s: 15,664 M9 rows, as before, plus 7,224 scaled rows (origins: 3,764 with a band, 1,732 with no scale yet, 328 with no actual; the grid's cases, baseline only: 772, 292, 336). Its misses are the same as the nov.25 build's (`errors_sha256` equal), and its 15,664 pooled and own rows are identical to that build's, value for value.
- **Reproduce.** `ranges reproduce` on the new build: OK, 5,496 misses and 22,888 ranges checked (64 s). On the nov.25 two-pool build: OK, 5,496 and 15,664 (60 s), with no scaled rows expected.
- **The report.** `ranges scaled-test` on the new build says "Stored scaled rows on this test: 4480; equal to the ones computed here: yes", and the rest of its report is the same, line for line, as on the nov.25 build: revenue failed too wide (pooled) and met on average (scaled), EBIT failed too wide both ways, with 3 → 5 and 3 → 7 companies in 65–95%, as in v0.10.113.

## Alternatives considered

- **A separate table for scaled rows** (`range_scaled_results`). Avoids rebuilding `range_results`, but every reader would join two tables for one concept, and `reproduce_build` would compare two shapes. Rejected: one table, one key, one reproduce loop.
- **Store the fallback band as the scaled row** (what the screens show). The same band would then live under two pools, and the scaled method's own coverage could only be read by filtering a flag. Rejected (rule 2); the screens' reading rule stays in `run_ranges.merged_scaled_rows`.
- **Make the screens read the stored pool.** `run_ranges` and `track_record` build every range in memory for any date, which a stored build (one actuals date) cannot serve. Not changed, as in part 2b's *Alternatives*.
- **No opt-out flag.** Rejected: the scaled pool adds about half again to a build's origin rows (one baseline pool beside two), and a quick two-pool rebuild is still useful when only M9's report is wanted; the flag is kept (rule 8).

## Files to change

- New: `shared_kernel/migrations/0027_range_scaled.sql`, `tests/evaluation/test_ranges_scaled_stored.py` (the migration's test is in it).
- `domains/evaluation/ranges.py` (`RESULT_COLUMNS`, `build_rows`, `run_build`, `reproduce_build`), `domains/evaluation/scaled_ranges.py` (`subject_rows` gains `run_id`, `seed` and the scale columns; the stored-rows line), `domains/evaluation/__main__.py` (`--no-scaled`), `domains/evaluation/ranges_report.py` (pool filters, if any reader lacks one).
- On merge: `docs/versions.md`, `docs/team-sync.md`, #785's comment.

## Design review (dec.10.2026)

- **Explainer**: seventeen points. Taken: the subjects (4), the seed and `scaled_no_basis` (3), the `missing` status (7), the floor and what `left_out` counts (8), the mismatch lines (9), the flag contradiction (10), the report's subset (11), the readers named (12), malformed notes (13), the status line (14), the snapshot and where times go (15), #807 named (16), tolerances (17), the current head (1). Answered: (2) `subject_rows` keeps its signature; the new `stored_rows` wraps it. (5) `known()` is only called with M9's pools; the scaled pool goes through `scaled_ranges.scaled_ranges`, which calls `known(..., "pooled", ...)`. (6) Not stored; the screens' rule is `run_ranges.merged_scaled_rows`, unchanged.
- **Analyst: GO with changes.** Blockers taken: (1) `scale` stays the `Scale` object in memory, flattened only by `stored_rows`; (2) no new key reaches the screens' rows; (3) the stored-rows line compares the report's own subset, plain `scaled` only; (4) `RATIO` for the scales, exact counts, and a 1e-6 mutation test. Ideas taken: (5) five columns; (6) `n_quarters` documented as the method computes it, not changed (changing it would move a stored number of v0.10.113's method); (7) `STORED_POOLS`, `POOLS` unchanged; (8) the 0016 pattern and marker; (9) "about half again". (10) Confirmed: `run_id` never NULL, seeds cannot collide, forecasts equal M9's.
- Professor not run: no method changes; the method was reviewed in #125.

## PR review (dec.10.2026)

- **Gatekeeper: GO.** 884 evaluation and kernel tests, ruff clean; the migration copies all 21 old columns by name and keeps the key; counts and seeds are now compared exactly (stricter than before); on the real database, read-only, the new build's 7,224 scaled rows and its 15,664 pooled and own rows equal to the nov.25 build's (0 differences both ways). Four mutations: three caught; the fourth (the pairs count stored in the quarters column) survived, because the fixture had one pair per quarter: a test with distinct values added in the record PR, and that mutation now fails. Ideas: the doc named a migration test file that lives elsewhere (fixed); the migration test does not reproduce a build after migrating (covered by Step 4 on real data).

## Product impact

None on the app's path: `run_ranges` and `track_record` do not read `range_results`, and no field, code or text they return changes (`tests/evaluation/test_golden_plain.py`, #807, freezes both calls without options; the scaled rows' keys are pinned by test in Step 1). No brief question is served, changed or broken. For the front-end team: the numbers behind "the scaled range held X% of the time" in the evaluation reports are now stored and checked to the cent, like M9's.

## Data

Step 4 needs the stored snapshot (`/mnt/project-files/warren-data/`); no download, no AI calls, no cost.

## Where the work stopped

dec.10.2026: merged. Found on the way, filed as #811: a property test of `relative_width` fails on a float-cancellation example, on `main` too.
