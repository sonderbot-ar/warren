# Backlog #785 item 5 part 2b: the track record on the scaled range

Issue: https://github.com/sonderbot-ar/warren/issues/785 · Branch `backlog-785-scaled-stored` · Follows v0.10.117 (`docs/designs/backlog-785-scaled-on-runs.md`) and v0.10.118 (`docs/designs/backlog-785-streak.md`).

## Problem

v0.10.117 gave any run a third band, the **scaled** range (#125: every company's past misses resized to this company's typical miss), and that band's track record on the run's own date, behind `run_ranges(..., scaled=True)`. That is brief Q5's "¿Qué tan seguro?" panel.

Brief Q6, the company's track record (`track_record`, backlog #145), still scores only M9's two pools, `pooled` and `own`. When the app switches the shown range to the scaled one, the forecast screen would say "this range held X% of the time for Walmart" from the scaled range while the track-record screen would say a different figure from the pooled range. v0.10.117's *Product impact* promised the two would not disagree: "Q6 on the scaled pool goes with part 2". The front-end team asked for the same on #785 (its answer of dec.09, item 6, and the design review of #795).

Part 2 on #785 had two pieces: (a) Q6 on the scaled range, and (b) a stored `scaled` pool in `range_results`, built and checked by `ranges reproduce`, for the evaluation reports. This doc does (a), which is on the app's path. (b) is not on the app's path (`run_ranges` and `track_record` build every range in memory, as they do for M9's pools today) and stays open on #785 as part 2c.

## The rule

Nothing new is measured or tuned. `track_record(conn, ticker, as_of, ..., scaled=False)`; with `scaled=True`:

1. **The rows.** `run_ranges.scored_origin_rows(..., scaled=True)` already returns each origin's rows under the scaled pool as the forecast screen would show them (`merged_scaled_rows`: the scaled band, or the pooled band relabelled `scaled` with `fallback: true` where the company has no scale yet). The track record reads those rows with the same deduplication (`dedup_scored`: one row per company, target quarter, horizon, pool and item, the earliest origin's) and the same cut (origins dated 2021-01-01 to the day before `as_of`, actuals filed by `as_of`).
2. **Each row** (`Row.items[item].ranges`) gains a `scaled` entry, a `RangeHeld` like the other two, with a new field `fallback`: `true` when the pooled band stood in, `false` for a scaled band, `null` on the `pooled` and `own` entries and on a gap. Warm-up and gaps follow the existing rules (`warm_up` before 2021; `no_history` with `pool: "scaled"` and `min_errors` 20, M9's pooled minimum, which is also the scaled minimum `scaled_ranges.MIN_POOL`).
3. **Each summary cell** (`Summary.ranges`) gains a `scaled` `RangeCell`, computed by the same `range_cell` on the scaled rows: inside, below, above, share, interval, verdict, width, the other companies' share (their scaled rows), `share_by_origin`, the basis-change counts, Wilson. One new field on every `RangeCell`: `n_fallback`, the rows of the cell whose band was the pooled one standing in; `null` on `pooled` and `own`.
4. **The headline stays the pooled range** (`HEADLINE_CELL` unchanged), because the screen still shows the pooled range. Which cell leads once the app switches is the front-end team's call; the field is already there (`headline.pool`), and this item adds no switch.
5. **One new note** on the call, only with `scaled=True`: `scaled_included` (params `fallback_pool: "pooled"`, `min_own_pairs` 12, `min_own_quarters` 8): "the scaled range resizes every company's past misses to this company's typical miss; until the company has 12 of its own misses on 8 quarters, the pooled range stands in and the row says so (fallback)". The minimums are `scaled_ranges.MIN_OWN_PAIRS` and `MIN_OWN_QUARTERS`.
6. **The command** `python -m domains.evaluation track-record --ticker T [--as-of D] [--scaled] [--json]`; the text adds a scaled column to the summary, Wilson and per-quarter tables only with `--scaled`.

**The two screens agree, by test.** For a run of company T dated D, `run_ranges(run, scaled=True)`'s `scaled` company-scope coverage cell (one row per origin, every horizon) has the same inside, below, above and share as `track_record(T, D, scaled=True)`'s all-horizons `scaled` cell's per-origin count (`share_by_origin`), as the pooled cells already do. Same for `n_fallback`.

**Without the flag nothing changes**: no field, code, text or number. The new fields (`fallback`, `n_fallback`) are added with default `null`, so the JSON gains two keys whose value is `null` everywhere unless `scaled=True`. This is the only change the app sees without the flag. (Alternative: leave them out of `to_dict` when `null`; rejected, every other gap in the call is an explicit `null`.)

## Plan

**Step 0. This doc and its review.** Explainer, analyst, professor, and the front-end lead on *Product impact*. Exit: review recorded below.

**Step 1. The scaled pool in the track record.** `track_record(..., scaled=False)`, `RangeHeld.fallback`, `RangeCell.n_fallback`, `_no_history` for `scaled`, the note, the pools passed through `rows_for` and `summaries`, the render and `--scaled`. Tests (`tests/evaluation/test_track_record_scaled.py`):
- without the flag, `to_dict()` equals the call before this change except the two `null` keys, and the text is byte for byte the same;
- with it, the `pooled` and `own` entries and cells are unchanged;
- a company with a scale gets `fallback: false` rows whose p10 and p90 are the scaled rows' (`scaled_ranges.subject_rows`); one with too few own misses gets `fallback: true` rows equal to its pooled rows, and the cell's `n_fallback` counts them;
- the two screens agree: the scaled company cell of `run_ranges` equals the track record's `share_by_origin` and `n_fallback`, on a fixture with both scaled and fallback rows;
- warm-up and `no_history` on the scaled entry; the note only with the flag; `--scaled` in the CLI.
Exit: `pytest`, `ruff check`, `ruff format --check` clean.

**Step 2. On real data.** The dec.08 snapshot: `track-record --scaled` for all eight companies as of 2026-11-30, (i) pooled and own cells identical to the call without the flag, (ii) the agreement check against `ranges run --scaled` on one stored run per company on its own date, (iii) timing with and without the flag (the scaled rows are kept per process like M9's, `run_ranges._kept`). Results below. Exit: the checks pass and the numbers are recorded.

## Alternatives considered

- **Store the scaled pool first (part 2c) and read it here.** Rejected for now: the track record never reads `range_results` (it builds M9's ranges in memory from the stored misses, backlog #477 item 2), so storing first would add a second path to the same numbers. The stored pool is for `ranges reproduce` and the evaluation reports.
- **Score the scaled rows without the fallback (drop the rows with no scale).** Rejected: the screen shows the pooled band on those rows, so its record must count them; `n_fallback` lets a reader take them out.
- **Make the scaled range the headline now.** Rejected: the app still shows the pooled range; switching is the front-end team's, with the owner's sign-off.

## Files to change

- `domains/evaluation/track_record.py`: the flag, the fields, the note, the render.
- `domains/evaluation/__main__.py`: `--scaled` on `track-record`.
- `tests/evaluation/test_track_record_scaled.py`: new.
- `docs/designs/backlog-785-scaled-track-record.md`: this doc; `docs/build-plan.md` is unchanged (a backlog item).

## Product impact

- **Serves brief Q6** ("¿Qué tan bien ha pronosticado Warren a esta empresa?") on the range Q5 will show, so the two screens give the same coverage figure once the app passes `scaled=True` to both calls.
- **Adds** (only with `scaled=True`): a `scaled` entry in every row's `ranges` and every summary's `ranges`; the note code `scaled_included` (params `fallback_pool`, `min_own_pairs`, `min_own_quarters`), which needs a Spanish sentence before it is shown. **Adds always**: `fallback` on `RangeHeld` and `n_fallback` on `RangeCell`, `null` without the flag.
- **Changes or breaks**: nothing. No field, code, English text or number the app reads today is renamed, removed or moved. The headline stays the pooled range.
- **Speed**: Step 2 measures it; the scaled rows add one build per origin, kept for the process.

## Review

(Step 0.)

## Results

(Step 2.)
