# Backlog #785 item 5 part 2b: the track record on the scaled range

Issue: https://github.com/sonderbot-ar/warren/issues/785 · Branch `backlog-785-scaled-stored` · Follows v0.10.117 (`docs/designs/backlog-785-scaled-on-runs.md`) and v0.10.118 (`docs/designs/backlog-785-streak.md`).

## Problem

v0.10.117 gave any run a third band, the **scaled** range (#125: every company's past misses resized to this company's typical miss), and that band's track record on the run's own date, behind `run_ranges(..., scaled=True)`. That is brief Q5's "¿Qué tan seguro?" panel.

Brief Q6, the company's track record (`track_record`, backlog #145), still scores only M9's two pools, `pooled` and `own`. When the app switches the shown range to the scaled one, the forecast screen would say "this range held X% of the time for Walmart" from the scaled range while the track-record screen would say a different figure from the pooled range. v0.10.117's *Product impact* promised the two would not disagree: "Q6 on the scaled pool goes with part 2". The front-end team asked for the same on #785 (its answer of dec.09, item 6, and the design review of #795).

Part 2 on #785 had two pieces: (a) Q6 on the scaled range, and (b) a stored `scaled` pool in `range_results`, built and checked by `ranges reproduce`, for the evaluation reports. This doc does (a), which is on the app's path. (b) is not on the app's path (`run_ranges` and `track_record` build every range in memory, as they do for M9's pools today) and stays open on #785 as part 2c.

## The rule

Nothing new is measured or tuned. `track_record(conn, ticker, as_of, ..., scaled=False)`; with `scaled=True`:

1. **The rows.** `run_ranges.scored_origin_rows(..., scaled=True)` already returns each origin's rows under the scaled pool as the forecast screen would show them (`merged_scaled_rows`: the scaled band, or the pooled band relabelled `scaled` with `fallback: true` where the company has no scale yet). The track record reads those rows with the same deduplication (`dedup_scored`: one row per company, target quarter, horizon, pool and item, the earliest origin's) and the same cut (origins dated 2021-01-01 to the day before `as_of`, actuals filed by `as_of`).
2. **Each row** (`Row.items[item].ranges`) gains a `scaled` entry, a `RangeHeld` like the other two, with a new field `fallback`: `true` when the pooled band stood in, `false` for a scaled band, `null` on the `pooled` and `own` entries and on a gap. Warm-up and gaps follow the existing rules (`warm_up` before 2021; `no_history` with `pool: "scaled"` and `min_errors` `scaled_ranges.MIN_POOL`, 20). A scaled row has `no_history` only when the pooled band standing in has none too (a scaled band needs 20 resized misses, a subset of the pooled ones, `scaled_ranges.py:124`).
3. **Each summary cell** (`Summary.ranges`) gains a `scaled` `RangeCell`, computed by the same `range_cell` on the scaled rows as shown (fallback rows included, since the screen showed them): inside, below, above, share, interval, verdict, width, the other companies' share (their scaled rows as shown), `share_by_origin`, the basis-change counts, Wilson. New fields on every `RangeCell`, `null` on `pooled` and `own` (review, analyst 1–3 and 5, professor 1):
   - `n_fallback`: the cell's deduplicated rows whose band was the pooled one standing in; `n_fallback_by_origin`: the same counted one row per origin, the count `run_ranges`' `scaled` cell gives (`run_ranges.py:658`);
   - `without_fallback`: the cell's rows the scaled rule itself produced, `{inside, below, above, n_rows, n_quarters, share, verdict, missing}` (verdict by the same 65–95% rule; `missing` is `few_scored` under 12 quarters, and then no verdict), so the scaled method can be judged on its own rows without the app computing anything. On the dec.08 snapshot the fallback rows move verdicts (analyst: Coca-Cola revenue 90.0% held as shown, 98.8% too wide without them);
   - `others_n_fallback`: the fallback rows among the other companies' rows behind `others_share`.
4. **The headline stays the pooled range** (`HEADLINE_CELL` unchanged), because the screen still shows the pooled range. Which cell leads once the app switches is the front-end team's call; the field is already there (`headline.pool`), and this item adds no switch.
5. **One new note** on the call, only with `scaled=True`: `scaled_included` (params `fallback_pool: "pooled"`, `min_own_pairs` 12, `min_own_quarters` 8, `min_pool` 20, `n_fallback_rows`, the company's deduplicated fallback rows over all items and horizons): "the scaled range resizes every company's past misses to this company's typical miss; where the company had fewer than 12 misses of its own on 8 quarters at that horizon, or fewer than 20 resized misses, the pooled range stood in and the row says so (fallback). Those rows are all among the first forecasts scored (2021), so the difference between the scaled and pooled records mixes method and period; `without_fallback` gives the scaled rows alone." The minimums are `scaled_ranges.MIN_OWN_PAIRS`, `MIN_OWN_QUARTERS` and `MIN_POOL`, the same reasons as `run_ranges`' `scale_not_yet` (analyst 4, professor 2). The note is sent whenever the flag is on, also when `n_fallback_rows` is 0, so its presence says the scaled entries are there (front-end idea declined: the app reads the count).
6. **The command** `python -m domains.evaluation track-record --ticker T [--as-of D] [--scaled] [--json]`; the text adds a scaled column to the summary, Wilson and per-quarter tables only with `--scaled`.

**The two screens agree, by test.** For a run of company T dated D, `run_ranges(run, scaled=True)`'s `scaled` company-scope coverage cell (one row per origin, every horizon) has the same share as `track_record(T, D, scaled=True)`'s all-horizons `scaled` cell's `share_by_origin`, and its `n_fallback` equals the cell's `n_fallback_by_origin` (analyst 1–2: the deduplicated counts differ by design, so the test compares the per-origin ones).

**Without the flag nothing changes**: no field, code, text or number, and no `scaled` entry in any `ranges`. The new fields (`fallback` on `RangeHeld`; `n_fallback`, `n_fallback_by_origin`, `without_fallback`, `others_n_fallback` on `RangeCell`) are added with default `null`, so the JSON gains those keys with `null` everywhere unless `scaled=True`. This is the only change the app sees without the flag. (Alternative: leave them out of `to_dict` when `null`; rejected, every other gap in the call is an explicit `null`.)

## Plan

**Step 0. This doc and its review.** Explainer, analyst, professor, and the front-end lead on *Product impact*. Exit: review recorded below.

**Step 1. The scaled pool in the track record.** `track_record(..., scaled=False)`, `RangeHeld.fallback`, `RangeCell.n_fallback`, `_no_history` for `scaled`, the note, the pools passed through `rows_for` and `summaries`, the render and `--scaled`. Tests (`tests/evaluation/test_track_record_scaled.py`):
- without the flag, `to_dict()` equals the call before this change except the five `null` keys (`fallback`, `n_fallback`, `n_fallback_by_origin`, `without_fallback`, `others_n_fallback`), and the text is byte for byte the same;
- with it, the `pooled` and `own` entries and cells are unchanged;
- a company with a scale gets `fallback: false` rows whose p10 and p90 are the scaled rows' (`scaled_ranges.subject_rows`); one with too few own misses gets `fallback: true` rows equal to its pooled rows, and the cell's `n_fallback` counts them;
- the two screens agree: the scaled company cell of `run_ranges` equals the track record's `share_by_origin` and `n_fallback`, on a fixture with both scaled and fallback rows;
- warm-up and `no_history` on the scaled entry; the note only with the flag; `--scaled` in the CLI.
Exit: `pytest`, `ruff check`, `ruff format --check` clean.

**Step 2. On real data.** The dec.08 snapshot: `track-record --scaled` for all eight companies as of 2026-11-30, (i) pooled and own cells identical to the call without the flag, (ii) the agreement check against `ranges run --scaled` on one stored run per company on its own date, (iii) timing with and without the flag (the scaled rows are kept per process like M9's, `run_ranges._kept`). Results below. Exit: the checks pass and the numbers are recorded.

## Alternatives considered

- **Store the scaled pool first (part 2c) and read it here.** Rejected for now: the track record never reads `range_results` (it builds M9's ranges in memory from the stored misses, backlog #477 item 2), so storing first would add a second path to the same numbers. The stored pool is for `ranges reproduce` and the evaluation reports.
- **Score the scaled rows without the fallback (drop the rows with no scale).** Rejected as the shown figure: the screen shows the pooled band on those rows, so its record must count them. Both are given: the cell as shown, and `without_fallback`.
- **Make the scaled range the headline now.** Rejected: the app still shows the pooled range; switching is the front-end team's, with the owner's sign-off.

## Files to change

- `domains/evaluation/track_record.py`: the flag, the fields, the note, the render.
- `domains/evaluation/__main__.py`: `--scaled` on `track-record`.
- `tests/evaluation/test_track_record_scaled.py`: new.
- `docs/designs/backlog-785-scaled-track-record.md`: this doc; `docs/build-plan.md` is unchanged (a backlog item).

## Product impact

- **Serves brief Q6** ("¿Qué tan bien ha pronosticado Warren a esta empresa?") on the range Q5 will show, so the two screens give the same coverage figure once the app passes `scaled=True` to both calls.
- **Adds** (only with `scaled=True`): a `scaled` entry in every row's `ranges` and every summary's `ranges`; the note code `scaled_included` (params `fallback_pool`, `min_own_pairs`, `min_own_quarters`, `min_pool`, `n_fallback_rows`), which needs a Spanish sentence before it is shown. **Adds always**: `fallback` on `RangeHeld`; `n_fallback`, `n_fallback_by_origin`, `without_fallback` and `others_n_fallback` on `RangeCell`, all `null` without the flag.
- **For the front-end team when the app switches** (front-end lead, condition 1): the brief's Q6 line "lead with the `headline` cell" would then put a pooled record beside a scaled range; lead with the `scaled` cell at the headline's item and horizon. That is a brief change for the owner's screen sign-off, not an engine field.
- **Changes or breaks**: nothing. No field, code, English text or number the app reads today is renamed, removed or moved. The headline stays the pooled range.
- **Speed**: Step 2 measures it; the scaled rows add one build per origin, kept for the process.

## Review

Design review, dec.10.2026 (explainer, analyst on the dec.08 snapshot, professor, front-end lead).

- **Analyst** (NO-GO, 4 blockers, all taken): (1) `n_fallback` deduplicated cannot equal `run_ranges`' per-origin count (Apple 10 vs 22): `n_fallback_by_origin` added and the agreement test compares it; (2) `share_by_origin` is one number, so the agreement is claimed on the share only; (3) fallback rows move verdicts (KO, CAT revenue held → too wide without them) and `n_fallback` alone can't take them out: `without_fallback` added; (4) the note's reason was incomplete (also fewer than 20 resized misses, per horizon): reworded with `min_pool`. Suggestions taken: `others_n_fallback` (5), the dedup effect said in Results (6), `_no_history` with `MIN_POOL` (7). Checked: every deduplicated scaled row comes from the same origin as its pooled partner (0 of 1,416 differ); no scaled row lacks a pooled partner; speed about 5 s cold.
- **Professor** (NO-GO, 1 blocker, taken): the fallback rows' own counts are needed to judge the scaled rule apart (Christoffersen 1998 assumes one hit process): `without_fallback`. Suggestion 2 taken (the note says method and period are confounded). Suggestion 3 (Wilson under overlapping horizons, Diebold & Mariano 1995) is M9's inherited caveat, already a note on h ≥ 2 cells; not repeated. Ideas (credibility weighting, Bühlmann 1967; shading fallback quarters; coverage with width) left for the lessons.
- **Front-end lead** (no blocker): conditions on its side recorded in *Product impact*; ideas: send the note only when fallback rows exist (declined, the count is in the params), a `headline_scaled` (declined, which cell leads is the app's call with the owner), timing in Results (taken).
- **Explainer**: 16 gaps, mostly terms defined in the linked docs (#125, part 1). Taken: whether `scaled` appears without the flag (it doesn't, said), `no_history` for a scaled row (said), which count the agreement compares (said).

PR review (#806): **gatekeeper GO**, no blockers. It compared the branch with `main` on the real database for Walmart and Apple without the flag: text byte for byte the same, JSON equal less the five `null` keys; it found the doc said two keys (fixed here). Backlog idea: a frozen golden file of the call without the flag (filed).

## Results

Step 2, dec.10.2026, on the dec.08 snapshot (`warren-20261208T103214Z`), `track_record(T, 2026-11-30)` with and without `scaled=True`, all eight companies.

- **Pooled and own unchanged:** every row's and every summary's `pooled` and `own` entries are equal with and without the flag, for all eight companies.
- **The two screens agree:** for each company's latest stored run (dated 2026-10-30), `run_ranges(run, scaled=True)`'s `scaled` company coverage cell has the same share as the track record's all-horizons `scaled` `share_by_origin` on that date, and the same fallback count (`n_fallback_by_origin`), for revenue and EBIT, 8 of 8.
- **Speed:** 3.7–6.2 s without the flag; 6.8–9.4 s with it on a cold process; 2.6–4.8 s warm (the scaled rows are kept per process). The Q6 screen already needs a loading state; this adds about 3 s cold.

All horizons together, deduplicated rows (one per target quarter and horizon), as of 2026-11-30. Each company has 10 fallback rows per item, all from 2021 origins (dedup keeps the earliest origin, so fallback is 11–12% of these rows against 8–11% counted per origin, analyst 6).

| Company | Revenue: pooled | Scaled as shown | Scaled rows alone | EBIT: pooled | Scaled as shown | Scaled rows alone |
|---|---|---|---|---|---|---|
| Apple | 79% held | 59% too narrow | 62% too narrow | 90% held | 81% held | 84% held |
| Caterpillar | 71% held | 91% held | 99% too wide | 100% too wide | 91% held | 89% held |
| J&J | 89% held | 76% held | 75% held | 82% held | 78% held | 75% held |
| Coca-Cola | 88% held | 90% held | 99% too wide | 74% held | 83% held | 85% held |
| Microsoft | 100% too wide | 82% held | 80% held | 92% held | 94% held | 100% too wide |
| P&G | 100% too wide | 86% held | 84% held | 93% held | 83% held | 85% held |
| Walmart | 100% too wide | 83% held | 80% held | 100% too wide | 94% held | 93% held |
| Exxon | 27% too narrow | 84% held | 94% held | 34% too narrow | 84% held | 94% held |

Read: on the scaled range, 15 of 16 company-items hold as shown (only Apple's revenue is too narrow, as #785 item 1 found); on the pooled range, 9 of 16. On the scaled rows alone, three verdicts change (Caterpillar and Coca-Cola revenue and Microsoft EBIT become too wide), because the 2021 fallback rows were the pooled range's misses. That is why both are given: the shown figure for the screen, the rows alone to judge the method.

