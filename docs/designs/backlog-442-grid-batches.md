# Backlog #442: the grid section's equalities as a test, and a later grid batch that drops a case

Issue: https://github.com/sonderbot-ar/warren/issues/442 (from the #189 reviews, PR #441) · Branch `backlog-442-grid-batches` · Version v0.10.166 when merged.

## Problem

The track record's grid section (Q6, v0.10.1, `domains/evaluation/track_record.py`) reads the newest clean grid batch only (`grid_batch`).

1. **Item 1.** #189 Step 3 checked on real data, by hand, that the section's rows are exactly the batch's scored baseline quarters and that every miss equals the batch's stored `error`. Nothing keeps those equalities true after a later change.
2. **Item 2.** If a later grid batch scores only some of the grid cases (say, only new post-cutoff dates), the section silently loses the cases it left out. Today such a case would be reported as `grid_cases_failed` ("could not be scored"), which is false: an older batch did score it.

Item 3 (a lesson and a paired view for the app) is front-end work and stays open on the issue.

## Plan

- **Step 0.** This design doc; build plan untouched (a backlog item, no milestone).
- **Step 1 (item 2).** `grid_batches(conn)`: every clean grid batch, newest first (`grid_batch` is its first). `scored_earlier(conn, batch_id, case_ids)`: of the cases the newest batch holds no forecast for, those an older clean grid batch holds a baseline row for (the same test `grid_cases_failed` uses), each with the newest such batch. `grid_section` names them in a new note `grid_cases_not_rescored` (params `case_ids`, `batch_id`, `older_batch_ids`, one per case in the same order) and keeps them out of `grid_cases_failed`. Rows still come from the newest batch only: mixing batches would mix actuals read on different days. Tests (`tests/evaluation/test_track_record_grid.py`): a case only an older batch scored is named as not re-scored, not failed; a case in no batch stays failed; a dirty older batch does not count; an older batch holding only a news row does not count, one whose forecast still awaited its actual does; with two older batches the newer is named; every case re-scored gives no note. Exit: green.
- **Step 2 (item 1).** `tests/evaluation/test_track_record_grid_snapshot.py`: on `data/warren.db` opened read-only, skipped when there is no database or no clean grid batch (so CI, which has no data, skips it), as of the batch's own `actuals_as_of` and as of 2024-06-30 (so the filed-by cut-off bites), for every company in the batch: the section's rows are exactly the batch's (case, horizon) pairs with both baseline items ok and filed by that day; every baseline and news miss equals the stored `error` (the baseline standing in where the case has no ok masked row) and `harness.score`; every grid case dated before the day lands in exactly one group (shown, `not_yet_scorable`, `grid_cases_not_rescored`, `grid_cases_failed`); and no company carries `grid_cases_not_rescored` (a check on the data, not an equality). Exit: green on the restored snapshot.

**Exit criterion:** all tests pass, Step 2 runs (not skipped) on the restored snapshot.

## Alternatives considered

- **Read a dropped case from the older batch.** Rejected: the older batch read its actuals on an earlier day, so one section would mix two vintages of "first reported" and two code versions. Naming the gap and asking for a full re-run is honest and cheap (a grid batch re-scores in minutes, no AI calls).
- **Refuse the section.** Rejected: the other cases are still right; a note is enough.
- **Pin #189's numbers (515 rows, +0.43% / +0.63%).** Rejected: they belong to `eval_2026-11-17_1`; the newest batch is `eval_2026-11-25_1` (532 rows). The test pins the equalities, not one batch's figures.
- **Run the snapshot test in CI.** Not possible: CI has no data, and the snapshot holds 1.2 GB.

## Files to change

- `domains/evaluation/track_record.py`: `grid_batches`, `scored_earlier`, the new note in `grid_section`.
- `tests/evaluation/test_track_record_grid.py`: Step 1's tests.
- `tests/evaluation/test_track_record_grid_snapshot.py`: Step 2 (new).
- `docs/designs/backlog-442-grid-batches.md` (this file); after merge `docs/versions.md`, `docs/team-sync.md`.

## Product impact

Brief Q6 (the track record). One new note code on the grid section, `grid_cases_not_rescored`, which the app needs a Spanish text for (suggested: "Warren no volvió a calificar {n} fechas en su última revisión; una revisión anterior sí lo hizo. Se dejan fuera hasta la próxima revisión completa."). It fires on no company today (the newest batch re-scored every case the older ones did). `grid_cases_failed` keeps its meaning and now lists only cases no batch ever scored (today XOM_2023-11-15 alone). No other call, field, code, text or number changes.

## Results on real data (Step 2, dec.19.2026)

On the restored snapshot `warren-20261210T104556Z` (schema 29), batch `eval_2026-11-25_1`, as of 2026-11-24: 532 grid rows over the eight companies (AAPL 67, CAT 68, JNJ 67, KO 68, MSFT 67, PG 68, WMT 62, XOM 65), exactly the batch's scored baseline quarters; every miss equals the stored error; clean grid batches stored: `eval_2026-11-25_1`, `eval_2026-11-17_1`, `eval_2026-11-03_1`; no case was dropped; `grid_cases_failed` names XOM_2023-11-15 only, which no batch scored. As of 2024-06-30 the same equalities hold (316 rows). The snapshot tests run in about 5 seconds.

## Design review

Analyst: GO, four notes, all taken. (1) `scored_earlier` counted any row of any variant while `grid_cases_failed` counts baseline rows: now both use a baseline row, and the note says the older batch *held a forecast*, true also of WMT's four latest cases in `eval_2026-11-17_1`, whose baseline rows await their actuals; two tests added. (2) At `actuals_as_of` no ok row is filed after the day, so the cut-off was never tested: the snapshot tests also run as of 2024-06-30. (3) A test that every grid case lands in exactly one group. (4) Review against the merge base (process note, no change).
