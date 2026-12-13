# Backlog #168: error-range follow-ups (per-quarter counts, what-if paths, a 100% record)

Status: in progress (dec.13.2026). Branch `backlog-168-range-follow-ups`. From the design and PR review of #144 (PR #166, `docs/designs/backlog-144-run-ranges.md`).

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

**Step 1. Per-horizon counts (item 1).** Every `Cell` gains `by_horizon`: a list, horizons 1–4 in order, of `{horizon, inside, below, above, n, n_quarters, share}` from the same rows the cell counts, with no interval and no verdict (each horizon has about a quarter of the rows; a verdict on 3–10 quarters would mislead). `share` is `None` when `n` is 0. The `horizons_pooled` note stays and its text adds "the counts per quarter are beside each cell". Text render: one indented line per cell, `q1 a/n, q2 b/n, …`.
Tests: the four horizons' `inside`, `below`, `above` and `n` sum to the cell's; a cell whose rows are all horizon 2 has zeros elsewhere with `share` None; the golden files are regenerated (this is a change meant to alter the plain output, `tests/evaluation/test_golden_plain.py`'s rule) and the PR says so.
Exit: tests green.

**Step 2. A bound for an all-or-nothing record (item 3).** When a judged cell's rows are all inside (share 1) or all outside (share 0), the bootstrap has nothing to resample. The cell gains `bound`, `[low, high]`, the exact (Clopper–Pearson) 90% two-sided interval treating each calendar quarter as one trial, since rows within a calendar quarter move together (the clustering M9's bootstrap already uses): with k clusters all inside, `[0.05^(1/k), 1]`; all outside, `[0, 1 − 0.05^(1/k)]` (`ranges_report.all_or_none_bound(k)`; the rule of three, 1 − 3/k, is its large-k approximation at 95% one-sided). `bound` is `None` otherwise, and `interval` is unchanged. When `bound` is set, `target_in_interval` is read against it, the verdict stays the share's (a 100% record is still "too wide": a range that never misses is wider than an 80% range should be), and the cell gets the note `all_or_none` with `k`, the bound and the sentence "every one of the k calendar quarters fell inside its range, so resampling them always gives 100%; with k quarters, the share could still be as low as X% (90% interval, each calendar quarter counted once)".
Tests: k = 1, 14 and 30 give 0.05, 0.807… and 0.905… (exact); all-inside and all-outside cells set `bound` and the note; a cell with one row outside has `bound` None; `target_in_interval` follows the bound (k = 10: True; k = 30: False); property test: the bound's low end rises with k and stays in (0, 1).
Exit: tests green.

**Step 3. What-if paths, code versions, own minimum, field text (items 2, 5, 6, 7).**
- A run with `parent_run_id` set is compared, quarter by quarter for horizons 1–4, with its first ancestor that has no parent (the run built from data). If any quarter's revenue or EBIT output differs, `RunRanges.notes` gains `path_not_baseline` with `parent_run_id`, `root_run_id` and the changed periods, and the sentence "this is a what-if run whose revenue or operating profit differs from the forecast built from data; the range applies Warren's past misses to it, but those misses measure the baseline's forecasts, not this path". The range is still built (a student exploring a what-if still sees a band) and `basis` stays `baseline`, since the misses are the baseline's. A what-if that moves only rates or shares (same path) gets no note. Equality is exact: a child copies its parent's untouched rows (`whatif._child_rows`).
- `code_differs` reads only origins with `as_of` before the run's date, the ones whose misses the run can use.
- `Band.basis_changes`'s comment, and the design doc of #144, say it counts a miss once when either item is flagged.
- A test that 11 own misses are `no_history` and 12 are a band.
Tests: a margin what-if child gets the note with the right periods; a risk-free what-if does not; a child of a child reaches the root; a baseline run has no note; `code_differs` ignores an origin dated after the run (and still fires for one before).
Exit: tests green; `python -m domains.evaluation` run-ranges on a stored run of each company gives the same bands as `main` (no band number moves).

**Results** go below after Step 3: on the restored snapshot, which cells fire `all_or_none`, the per-horizon counts that differ most from the pooled share, and whether any stored what-if child gets the note.

## Item 4: not taken here

Exxon's own revenue band is wide because its misses are (2020 and oil). That is the job of the scaled range (#125, shown with `scaled=True` since v0.10.117) and of the open #785, which names Exxon "too wide". A note on one company's band would be a company-specific rule, which Decision 11 (companies as data) argues against. Closed as covered by #785, said so on #168.

## Alternatives considered

- **A full interval and verdict per horizon.** About 3–10 distinct quarters per horizon per company; M9's own minimum is 12 (`MIN_QUARTERS`). Counts without a verdict show the pattern without claiming one.
- **Wilson instead of Clopper–Pearson.** Wilson at share 1 gives k/(k + z²) ≈ 0.73 at k = 7 against exact 0.65; it is less conservative at the extremes, where this bound is used. Exact is simple here (a closed form) and is what the rule of three approximates.
- **Replace the bootstrap interval when degenerate.** Changes a field the app reads and the frozen output's meaning; a separate `bound` keeps both honest.
- **Refuse what-if runs.** The app's what-if screen would lose its range; a flag says what the range is.

## Files to change

- `domains/evaluation/run_ranges.py`, `domains/evaluation/ranges_report.py`
- `tests/evaluation/test_run_ranges.py`, `tests/evaluation/golden/run_ranges_plain.*`
- this doc; on merge `docs/versions.md`, `docs/team-sync.md`, the issue

## Product impact

Serves brief Q5 (the forecast and its range, `docs/product/brief.md`), whose answer screen reads `run_ranges` (`webapp/answer.py` on the F2 branch). Added, nothing renamed or removed: `Cell.by_horizon`, `Cell.bound`, the notes `all_or_none` (cell) and `path_not_baseline` (run). Changed: `target_in_interval` on an all-or-nothing cell (from the bound), the `horizons_pooled` sentence, and `code_differs` firing less often. The screen today shows `interval` as "low–high": on Microsoft-like records it reads "100%–100%"; it should show `bound` when it is set ("al menos X%"). A what-if screen should show the `path_not_baseline` sentence beside the band. Both become one `front-end` issue after merge.
