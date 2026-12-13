# Backlog #845: the all-or-nothing bound, made cautious and consistent

Status: in design (dec.13.2026). Branch `backlog-845-bound-followups`. From the #168 design review (PR #844, `docs/designs/backlog-168-range-follow-ups.md`): the professor (dependence), the analyst (S1, one miss looking surer than none) and the gatekeeper (`track_record`'s cells).

## Problem

Since v0.10.136, a judged coverage cell of `run_ranges` whose rows all fell inside (or all outside) their range carries `bound`, the exact (Clopper–Pearson) 90% interval on its k calendar quarters, each counted as one independent trial (`ranges_report.all_or_none_bound`), and `target_in_interval` and `differs_from_all` read it instead of the bootstrap's degenerate [1, 1]. Three gaps remain:

1. **Dependence (professor).** One forecast origin forecasts four calendar quarters in a row, so neighbouring calendar quarters share misses (`ranges_report.block_bootstrap`'s docstring). The effective number of trials is below k, and the bound's low end too high. On the dec.10 snapshot the four all-inside cells have k = 23–24: bound low 88% at k, about 61% if every four neighbouring quarters count as one (⌈24/4⌉ = 6). The first rules 80% out; the second does not.
2. **Monotonicity (analyst S1).** With one calendar quarter carrying a miss, the cell goes back to the cluster bootstrap, which drops that quarter from about 1 − (1 − 1/k)^k ≈ 36% of resamples and can give an interval tighter than the bound with no miss at all. One miss can look surer than none.
3. **`track_record`'s cells** (`track_record.range_cell`) still use the bootstrap alone: a 100% cell reads 100–100%, `target_in_interval` is False and `differs_from_others` reads the degenerate interval. It carries the note `all_inside` ("the interval says nothing; read the width").

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor (a method change on an interval); the product lead on *Product impact*. Exit: review recorded below.

**Step 1. One exact bound for "none or one quarter off" (items 1 and 2), in `ranges_report`.**
- `exact_interval(x, n)`: the Clopper–Pearson 90% two-sided interval for x successes of n, found by bisection on the binomial tails (no new dependency; `math.comb`), with the closed forms at x = 0 and x = n. `all_or_none_bound(k, all_inside)` stays and returns `exact_interval(k, k)` or `exact_interval(0, k)`.
- `edge_bound(rows)`: on a cell's scored rows grouped by calendar quarter (`_clusters`), the side is `inside` when the row share is at least ½, else `outside`. A calendar quarter is *off* when any of its rows went the other way. With `off` ≤ 1 it returns `EdgeBound(side, k, off, low, high, n_blocks, low_blocks, high_blocks)`:
  - `low, high`: `exact_interval(k − off, k)` for `inside`, `exact_interval(off, k)` for `outside`; a calendar quarter counts as inside only when every forecast of it was (for `inside`; mirrored for `outside`), which never makes a share look surer than its row share does.
  - `n_blocks = ⌈k / 4⌉` (`BLOCK`, the forecast's four quarters), and `low_blocks, high_blocks` the same interval with k replaced by `n_blocks` and `off` kept (the off quarter's block counts as off): the most cautious reading, where every four neighbouring quarters count as one trial.
  - With `off` ≥ 2 it returns `None` and the bootstrap stands, as today.
- Monotone by construction: at the same k, one quarter off gives a lower `low` than none, and fewer trials (blocks) a lower `low` than k.

Tests (`tests/evaluation/test_ranges_report_845.py`): the closed forms (k = 1, 12, 14, 30 as #168 pinned); `exact_interval(9, 10)` and `(23, 24)` against the binomial tail equations to 1e-12 (P(X ≥ x; low) = 0.05, P(X ≤ x; high) = 0.05); properties (Hypothesis): at fixed n, `low` rises with x; `low_blocks ≤ low`; `edge_bound` with none off equals `all_or_none_bound`; one off gives a lower `low` than none at the same k; two off gives `None`; the outside side mirrors the inside.

**Step 2. `run_ranges` reads it.** `coverage_cells` calls `edge_bound` on the cell's rows when the cell is judged. `bound` is set from it (with none off, the same value as today); `target_in_interval` and `differs_from_all` read `bound` as today. Notes: none off keeps `all_or_none`; one off gets the new code `one_quarter_off`. Both gain the params `n_off`, `n_blocks`, `low_blocks`, `high_blocks` and `target_in_blocks` (is 80% inside the cautious interval), and a clause: "if every four neighbouring quarters count as one, since one forecast covers four, it could still be as low as Y%, so an 80% range is [ruled out either way | not ruled out on that count]". `one_quarter_off`'s sentence: "only 1 of the k calendar quarters had a forecast fall outside its range; counting a calendar quarter as inside only when every forecast of it was, the share could still be as low as X% (90% interval)" plus the same clause. `RANGE_NOTE_CODES` gains `one_quarter_off`. `target_in_interval` keeps reading the count on k, not on blocks: blocks of four fully dependent quarters is the extreme case, not an estimate, and the truth lies between; the note says both.

Tests (`tests/evaluation/test_run_ranges_845.py`): a cell with one calendar quarter off gets `bound`, the note `one_quarter_off`, and a `low` below the none-off cell's on the same k (the S1 case, which before this item gave a tighter bootstrap interval); a cell with two off has no `bound` and its interval unchanged; the all-inside cell's `bound` unchanged from #168's tests; `target_in_blocks` True at k = 24 and False at k = 60 (low_blocks at 15 blocks = 0.819); the golden output changes by added params only.

**Step 3. `track_record` reads it (item 3).** `RangeCell` gains `bound: list[float] | None = None` (last field). A judged cell (`missing` None and an interval) with `edge_bound` set carries it; `target_in_interval` and `differs_from_others` read it. A judged all-inside cell carries `all_or_none` in place of `all_inside` (whose "the interval says nothing" is no longer true there); an unjudged all-inside cell keeps `all_inside`. One off gets `one_quarter_off`. The note texts are the ones from Step 2 (one builder, `run_ranges.edge_note`). The Wilson columns are unchanged.

Tests (`tests/evaluation/test_track_record_845.py`): a judged all-inside cell gets `bound`, `all_or_none` and `target_in_interval` from the bound; a few-scored all-inside cell keeps `all_inside` and no bound; a one-off cell gets `one_quarter_off`; `differs_from_others` follows the bound; the golden output changes by these fields and notes only.

**Step 4. Results on the dec.10 snapshot.** For the eight companies' newest runs (`run_ranges`) and the track record on the newest month: which cells gain a bound, which `target_in_interval` flips, and how many cells are 80%-ruled-out on k and on blocks. Exit: numbers recorded below; every stored run still reproduces (`python -m domains.analysis reproduce --all`).

## Alternatives considered

- **Judge on blocks (⌈k/4⌉) instead of k.** The professor's sensitivity, made the rule. Rejected as the default: it assumes four neighbouring quarters move as one, which overstates dependence (the misses of one origin on four quarters are correlated, not identical; M9's moving-block bootstrap already treats blocks as the unit only for resampling). Reported beside the bound instead, so a reader sees both ends.
- **An effective sample size from the observed autocorrelation.** Needs misses to estimate a correlation, and an all-inside record has none. Not possible exactly where it is needed.
- **The exact bound for every cell, the bootstrap nowhere.** The analyst's second option. It would change every coverage cell's interval, the field the app shows, and drop the dependence the bootstrap respects on cells with many misses. Rejected; the bound covers only the edge where the bootstrap fails.
- **Row-level Clopper–Pearson with one miss.** Counts rows, which repeat each quarter four times (one per horizon), so it would be far too sure. Rejected.

## Files to change

`domains/evaluation/ranges_report.py`, `domains/evaluation/run_ranges.py`, `domains/evaluation/track_record.py`, `domains/analysis/coded.py` (`RANGE_NOTE_CODES`), tests under `tests/evaluation/` (new files and the goldens), `docs/versions.md`, `docs/team-sync.md`.

## Product impact

Serves brief Q5 (the forecast and how often its range held). Added: the note `one_quarter_off`; params `n_off`, `n_blocks`, `low_blocks`, `high_blocks`, `target_in_blocks` on `all_or_none` and `one_quarter_off`; `bound` on `track_record`'s range cells. Changed: a `run_ranges` cell with exactly one calendar quarter off now has `bound`, and its `target_in_interval` and `differs_from_all` read it; on `track_record`, a judged all-inside cell's `target_in_interval` and `differs_from_others` read the bound and its note is `all_or_none`, not `all_inside`. Nothing removed or renamed. The answer screen (#847 item 1, on the F2 branch) shows "al menos X%" from `bound`; it can now add the cautious figure from `low_blocks`, and should treat `one_quarter_off` as it treats `all_or_none`. A front-end issue follows the merge.

## Review

(pending)
