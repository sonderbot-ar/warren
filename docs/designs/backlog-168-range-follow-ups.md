# Backlog #168: error-range follow-ups (per-quarter counts, what-if paths, a 100% record)

Status: merged (dec.13.2026) as v0.10.136, PR #844 (merge `b7eb637`). Branch `backlog-168-range-follow-ups`. From the design and PR review of #144 (PR #166, `docs/designs/backlog-144-run-ranges.md`).

## Problem

`run_ranges` (`domains/evaluation/run_ranges.py`) gives any stored run its p10–p90 revenue and EBIT range and the range's track record. The #144 reviewers left seven points:

1. **Horizons pooled.** Each track-record cell pools forecast quarters 1–4 (note `horizons_pooled`). A too-narrow quarter 1 and a too-wide quarter 4 can cancel and look "held".
2. **What-if runs.** `basis: "baseline"` assumes the run's revenue and EBIT path is the baseline's. A what-if child run (#141, `parent_run_id` set) that changes a revenue or margin driver has a different path, and the baseline's past misses say nothing about how good *that* path is. Today the call says nothing.
3. **A 100% record gives a 100–100% interval.** When every scored row of a cell fell inside its range (Microsoft, Walmart and P&G's pooled ranges in #144's results), the calendar-quarter cluster bootstrap (`ranges_report.cluster_bootstrap`) resamples clusters that are all 100% and returns [1, 1]: it looks like certainty. The app shows it as "100%–100%".
4. **Exxon's own band.** 71 of its 81 own quarter-1 revenue misses exceed 12% (2020, oil).
5. **No 11/12 test for the own pool** (`ranges.MIN_ERRORS["own"]` = 12), as the pooled pool's 19/20 test has.
6. **`Band.basis_changes`** counts a miss once if revenue or EBIT is flagged, while coverage cells count per item; the field does not say so.
7. **`code_differs`** compares the run's code version with every ok origin's, including origins dated after the run, whose misses the run never uses.

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor; the product lead on *Product impact*. Exit: review recorded below.

**Step 1. Per-horizon counts (item 1).** Every `Cell` gains `by_horizon`: a list, horizons 1–4 in order, of `{horizon, inside, below, above, n, n_quarters, share}` from the same rows the cell counts, with no interval and no verdict (each horizon has about a quarter of the rows; a verdict on 3–10 quarters would mislead). `share` is `None` when `n` is 0. The `horizons_pooled` note stays as it is, text and params: `track_record` shares it (`track_record.py:680`), whose cells have no per-quarter counts (gatekeeper, PR #844). Text render: one indented line under each cell, `by quarter ahead (inside of rows): q1 a/n, q2 b/n, …`. `n_quarters` there counts company quarters, as on the cell.
Tests: the four horizons' `inside`, `below`, `above` and `n` sum to the cell's; a cell whose rows are all horizon 2 has zeros elsewhere with `share` None; the golden files are regenerated (this is a change meant to alter the plain output, `tests/evaluation/test_golden_plain.py`'s rule) and the PR says so.
Exit: tests green.

**Step 2. A bound for an all-or-nothing record (item 3).** A cell is *judged* when it has no `missing` and a bootstrap interval (`run_ranges.coverage_cells`). When a judged cell's rows are all inside (share 1) or all outside (share 0), the bootstrap has nothing to resample. The cell gains `bound`, `[low, high]`, the exact (Clopper–Pearson) 90% two-sided interval on the cell's own calendar quarters (`n_clusters`, here called k), each counted as one trial: with every quarter inside, `[0.05^(1/k), 1]`; with every quarter outside, `[0, 1 − 0.05^(1/k)]` (`ranges_report.all_or_none_bound(k, all_inside)`; the rule of three, 1 − 3/k, is its large-k form, Hanley & Lippman-Hand 1983). `bound` is `None` otherwise, and `interval` is unchanged. When `bound` is set, `target_in_interval` is `low ≤ 0.80 ≤ high` and `differs_from_all` is whether the all-companies share lies outside `bound` (analyst B1); the verdict stays the share's (a 100% record is still "too wide": a range that never misses is wider than an 80% range should be; Kupiec 1995, Christoffersen 1998). The cell gets the note `all_or_none`, params `side` (`inside` or `outside`), `n_calendar_quarters`, `low`, `high`, and the sentence, for `inside`: "every one of the k calendar quarters fell inside its range, so resampling them always gives 100%; counting each calendar quarter once and as independent, the share of calendar quarters inside could still be as low as X% (90% interval)"; for `outside`: "… fell outside its range …; the share … could still be as high as X%".
The bound assumes calendar quarters are independent; they are not quite (one origin forecasts four quarters in a row, `ranges_report.block_bootstrap`), so the true bound is somewhat lower. The sentence says so, and a dependence-aware bound is filed as a backlog issue.
Known edge (analyst S1): one quarter with a miss sends a cell back to the bootstrap, whose interval can then look tighter than the bound with no miss. Documented here and in the backlog issue; not fixed in this item.
Tests: k = 1, 12, 14 and 30 give 0.05, 0.7792…, 0.8074… and 0.9050… (exact); all-inside and all-outside cells set `bound`, the note and its params; a cell with one row outside has `bound` None and no note; `target_in_interval` is True at k = 12 and False at k = 14 (pinned, the boundary the professor named); `differs_from_all` follows the bound; property test: the low end rises with k and stays in (0, 1).
Exit: tests green.

**Step 3. What-if paths, code versions, own minimum, field text, a note catalogue (items 2, 5, 6, 7).**
- A run with `parent_run_id` set is compared with its parent (`whatif.revalue` refuses a what-if of a what-if, `whatif.py:687`, so the parent is the run built from data; the code raises if it is not). The comparison reads the rows behind revenue and EBIT, not stored outputs, so a root stored under older code does not raise a false alarm (analyst S3): for each of horizons 1–4, revenue from `revenue_seed` and `revenue_growth` (`financial_math.compound`, lag 4, as `dcf.compute`), EBIT as revenue × `operating_margin`, on the parent's rows and the child's. If any differ, `RunRanges.notes` gains `path_not_baseline`, params `parent_run_id` and `changed`: one entry per changed quarter, `{period, items}` with `period` the run's label (`FY2027Q3`) and `items` a subset of `revenue`, `ebit` (product lead). Sentence: "this is a what-if of RUN whose revenue or operating profit differs from the forecast built from data in quarters …; the range applies Warren's past misses to it, but those misses measure the baseline's forecasts, not this path". The range is still built and `basis` stays `baseline`. A what-if that moves only rates or shares gets no note.
- `code_differs` reads only ok origins with `as_of` before the run's date, the ones whose misses the run can use (a miss enters only once filed, after its origin).
- `Band.basis_changes`'s comment says it counts a miss once when either item is flagged, unlike coverage cells, which count per item.
- A test that 11 own misses are `no_history` and 12 are a band.
- `domains.analysis.coded.RANGE_NOTE_CODES`: every code `run_ranges` can put in a note or `missing` (the run's, a band's, a cell's), so the app's Spanish-key test covers them; a test scans `run_ranges.py` and `streak.py` for codes outside it. `horizons_pooled` does not change.
Tests: a margin what-if child gets the note with the right periods and items; a revenue-growth child names both items; a risk-free what-if gets none; a baseline run gets none; `code_differs` ignores an origin dated after the run and still fires for one before.
Exit: tests green; on the restored snapshot, `run_ranges` on a stored run of each company gives the same bands as `main`, and a margin and a risk-free what-if built on a real Walmart run show the note and no note (analyst S6: no what-if child is stored today).

**Results** (dec.13.2026, snapshot of dec.10.2026, the newest run of each of the eight companies, `run_ranges` without options on this branch and on `main`):

- **Bands:** identical on all eight runs (every quarter, every pool). Coverage cells: the same counts, shares, intervals, verdicts, `target_in_interval` and `differs_from_all`; only `by_horizon` and `bound` are added.
- **`all_or_none` fires on four company cells,** all on the pooled range, all inside: Microsoft revenue (24 calendar quarters, bound 88–100%), Walmart revenue and EBIT (23, 88–100%), P&G revenue (24, 88–100%). Each is still "too wide", and 80% stays outside the bound, so with this many quarters a 100% record does rule out an 80% range, even counted the cautious way.
- **Per quarter ahead** (pooled range, company cells): no cell hides a split. The widest spread is Apple revenue, 70% at quarter 2 against 93% at quarter 4 (pooled 82%); Exxon stays at 25–31% at every horizon, Caterpillar revenue 66–78%.
- **What-if paths:** no what-if child is stored. On a copy of the database, a Walmart what-if with the margin one point lower (`WMT_2026-10-30_3`) gets `path_not_baseline` with EBIT in all four quarters; one with the risk-free rate +25 bp gets no note (terminal growth follows the rate, but its fade does not reach year 1).
- One commit holds Steps 1–3: all three edit `coverage_cells` and `run_ranges` in the same lines.

## Design review

dec.13.2026: explainer, analyst, professor, and the product lead on *Product impact*. Professor GO; analyst NO-GO on one blocker, fixed; product lead: serves the screen, breaks nothing.

- Analyst B1 (blocker): `differs_from_all` still read the degenerate interval (`run_ranges.py:641-643`). Accepted: it reads `bound` when set.
- Analyst S3: exact comparison of stored outputs flags a rate-only what-if on a root stored under older code. Accepted: compare the rows behind revenue and EBIT.
- Analyst S4: a what-if of a what-if is refused (`whatif.py:687`). Accepted: no ancestor walk, an assert instead.
- Analyst S2 and professor: the bound is on calendar quarters, not rows, and assumes them independent. Accepted: the sentence says both; a dependence-aware bound goes to the backlog.
- Analyst S1 (one miss can look surer than none): documented, filed to the backlog.
- Analyst S5 (a root made under other owner method choices): filed to the backlog; it is a different check from the path.
- Analyst S6: no what-if child is stored; the exit check builds two on a real Walmart run.
- Professor: pin k = 12 and 14, fix the Wilson figure (0.72). Accepted.
- Product lead: `side`, `n_calendar_quarters`, `low` and `high` as params; `changed` as `{period, items}`; a note-code catalogue. Accepted, all three.
- Explainer (13 gaps): answered in the steps (what "judged" means, k per cell, the target rule, the all-outside sentence, the period format, the code_differs filter, the render line). Golden files: regenerated with the command in `tests/evaluation/test_golden_plain.py`, said in the PR. A cell with n = 0 has `missing` (`few_scored`) and so is never judged.
- Ideas for the front-end team (team-sync entry): a q1–q4 strip beside the pooled share; "too wide so far, but too few quarters to rule out 80%" when the verdict is too wide and the target is inside the bound.

## PR review

dec.13.2026, gatekeeper GO on PR #844 (ruff clean, tests green, CI green; golden diff adds keys and lines only; the changed `code_differs` test is stricter). Its notes, taken on the PR: the doc promised a new `horizons_pooled` sentence the code does not have (dropped from the doc: `track_record` shares that note); a raised error instead of an `assert` for a what-if of a what-if, with a test; the backlog issues #845 (dependence, one miss vs none, `track_record`'s cells) and #846 (method choices) filed; front-end issue #847.

## Item 4: not taken here

Exxon's own revenue band is wide because its misses are (2020 and oil). That is the job of the scaled range (#125, shown with `scaled=True` since v0.10.117) and of the open #785, which names Exxon "too wide". A note on one company's band would be a company-specific rule, which Decision 11 (companies as data) argues against. Closed as covered by #785, said so on #168.

## Alternatives considered

- **A full interval and verdict per horizon.** About 3–10 distinct quarters per horizon per company; M9's own minimum is 12 (`MIN_QUARTERS`). Counts without a verdict show the pattern without claiming one.
- **Wilson instead of Clopper–Pearson.** Wilson at share 1 gives k/(k + z²) ≈ 0.72 at k = 7 against exact 0.65; it is less conservative at the extremes, where this bound is used. Exact is simple here (a closed form) and is what the rule of three approximates.
- **Replace the bootstrap interval when degenerate.** Changes a field the app reads and the frozen output's meaning; a separate `bound` keeps both honest.
- **Refuse what-if runs.** The app's what-if screen would lose its range; a flag says what the range is.

## Files to change

- `domains/evaluation/run_ranges.py`, `domains/evaluation/ranges_report.py`
- `tests/evaluation/test_run_ranges.py`, `tests/evaluation/golden/run_ranges_plain.*`
- this doc; on merge `docs/versions.md`, `docs/team-sync.md`, the issue

## Product impact

Serves brief Q5 (the forecast and its range, `docs/product/brief.md`), whose answer screen reads `run_ranges` (`webapp/answer.py` on the F2 branch). Added, nothing renamed or removed: `Cell.by_horizon`, `Cell.bound`, the notes `all_or_none` (cell) and `path_not_baseline` (run). Changed: `target_in_interval` and `differs_from_all` on an all-or-nothing cell (from the bound), and `code_differs` firing less often. The screen today shows `interval` as "low–high": on Microsoft-like records it reads "100%–100%"; it should show `bound` when it is set ("al menos X%"). A what-if screen should show the `path_not_baseline` sentence beside the band. Both become one `front-end` issue after merge.
