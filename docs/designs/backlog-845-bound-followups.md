# Backlog #845: a miss never reads surer than no miss, a cautious count, and the track record's cells

Status: merged (dec.13.2026) as v0.10.140, PR #860 (merge `b94f428`). Branch `backlog-845-bound-followups`. From the #168 design review (PR #844, `docs/designs/backlog-168-range-follow-ups.md`): the professor (dependence), the analyst (S1, one miss looking surer than none) and the gatekeeper (`track_record`'s cells).

## Problem

Since v0.10.136, a judged coverage cell of `run_ranges` whose rows all fell inside (or all outside) their range carries `bound`, the exact (Clopper–Pearson) 90% interval on its k calendar quarters, each counted as one independent trial (`ranges_report.all_or_none_bound`), and `target_in_interval` and `differs_from_all` read it instead of the bootstrap's degenerate [1, 1]. Three gaps remain:

1. **Dependence (professor).** One forecast origin forecasts four calendar quarters in a row, so neighbouring calendar quarters share misses (`ranges_report.block_bootstrap`'s docstring; overlapping h-step forecasts have MA(h−1) errors, Hansen & Hodrick 1980). The effective number of trials is below k, and the bound's low end too high. At k = 24 the bound's low end is 88%; counting every four neighbouring quarters as one (⌈24/4⌉ = 6 trials) it is 61%. The first rules 80% out; the second does not.
2. **Monotonicity (analyst S1).** With one calendar quarter carrying a miss, the cell goes back to the cluster bootstrap. A resample leaves that quarter out with probability (1 − 1/k)^k ≈ 36% at k = 24, and those resamples read 100%, so the interval can be tighter than the bound with no miss at all: a record with a miss can read surer than a perfect one of the same length.
3. **`track_record`'s cells** (`track_record.range_cell`, around line 561) use the bootstrap alone: a 100% cell reads 100–100%, `target_in_interval` is False and `differs_from_others` reads the degenerate interval. It carries the note `all_inside` ("the interval says nothing; read the width").

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor; the product lead on *Product impact*. Exit: review recorded below.

**Step 1. The rule, in `ranges_report` (items 1 and 2).**
- `k` is the number of calendar quarters with at least one scored row (`_clusters`, the same clusters the bootstrap resamples). `run_ranges` today counts the bound's k over every row of the cell, scored or not (`run_ranges.py` `clusters`); a row is unscored only when its actual is not filed or it has no range, and Step 4 checks that the k of every cell that fires is unchanged on the snapshot. The cell's `n_clusters` field keeps its count.
- `perfect_bound(k, side)`: the exact 90% interval with every one of k trials on `side`, today's `all_or_none_bound` (kept): `[0.05^(1/k), 1]` inside, `[0, 1 − 0.05^(1/k)]` outside. Its low (inside) end is the 95% one-sided lower limit of Clopper & Pearson (1934).
- `edge_read(rows, interval)`, for a judged cell's scored rows and its bootstrap interval, returns the interval the cell is read by and why:
  - every row inside (outside): the perfect bound, reason `all_or_none` (today's behaviour);
  - otherwise, when the bootstrap's low end is above the perfect bound's low end on the same k (high end below it, for a cell mostly outside): the bootstrap interval with that end moved to the perfect bound's, reason `surer_than_perfect`. A record with a miss is never read as surer than a record with none could be;
  - otherwise none: the bootstrap stands.
  The side of a mixed cell is `inside` when its row share is at least ½. This works on the same quantity as the bootstrap (the row share), so there is no second estimand (analyst idea 3), and it holds for any number of quarters off, not only one (analyst blocker 1: under a cut at one quarter off, Walmart's scaled EBIT with two off would read surer than Coca-Cola's scaled revenue with one).
- `blocks_bound(k, side)`: the perfect bound on ⌈k/4⌉ trials (`BLOCK`): a cautious sensitivity where every four neighbouring quarters count as one, since one forecast covers four (Künsch 1989 for blocks). It is a sensitivity, not a bound on dependence: adjacent blocks still share origins and common shocks (2020, 2022) reach further (`ranges_report.py`, Limitations).

Tests (`tests/evaluation/test_ranges_report_845.py`): the closed forms as #168 pinned (k = 1, 12, 14, 30); `blocks_bound(24)` low = 0.05^(1/6) = 0.6070; a cell with every row inside gives `all_or_none` and today's bound; a cell with one quarter off whose bootstrap low is above the perfect low is moved down to it (`surer_than_perfect`), and one whose bootstrap low is already lower is left alone; the outside side mirrors; property (Hypothesis): for any cell, the read low end is at most the perfect low on the same k, and `blocks_bound` low ≤ `perfect_bound` low.

**Step 2. `run_ranges` reads it.** `coverage_cells` calls `edge_read` for each judged cell. `bound` is set whenever the reason is not none (with every row inside, the same value as today); `interval` stays the bootstrap's; `target_in_interval` and `differs_from_all` read `bound` when set. Notes:
- `all_or_none` keeps its sentence and params and gains `n_blocks` and `target_in_blocks` (is 80% inside `blocks_bound`), with the clause, inside side: "counted more cautiously, with every four neighbouring quarters as one since one forecast covers four (n_blocks trials), an 80% range is still ruled out" / "an 80% range is not ruled out"; outside side the same with "still ruled out" read on the high end. A yes or no, not a second percentage (analyst idea 4).
- `surer_than_perfect` (new), params `side`, `n_calendar_quarters`, `perfect_low` (or `perfect_high`), `low`, `high`. Inside: "resampling the k calendar quarters gave X%–Y%, surer than a record with no quarter outside its range could be (at least Z%, 90% interval), so the low end is read as Z%". Outside mirrored ("… no quarter inside … at most Z% …").
`RANGE_NOTE_CODES` gains `surer_than_perfect`. `target_in_interval` reads the count on k, not on blocks: the block count is a sensitivity and its yes or no sits in the note.

Tests (`tests/evaluation/test_run_ranges_845.py`): a cell with one quarter off whose bootstrap would read surer than perfect gets `bound` with the perfect low, the note, and `target_in_interval` from the bound; a cell with many misses keeps `bound` None and no note; the all-inside cell's `bound` is unchanged from #168's tests and its note gains the block params (`target_in_blocks` False at k = 24, True at k = 60, where 0.05^(1/15) = 0.819); the golden output changes by added params only.

**Step 3. `track_record` reads it (item 3).** `RangeCell` gains `bound: list[float] | None = None` (last field). A judged cell (`missing` None and an interval) reads `edge_read` as in Step 2; `target_in_interval` and `differs_from_others` read `bound` when set. `range_cell` passes its judged state to `_many_inside`: a judged all-inside cell carries `all_or_none` in place of `all_inside` (whose "the interval says nothing" is no longer true there); an unjudged one keeps `all_inside`. The note builders move to one public place, `run_ranges.edge_note`, used by both. The Wilson columns are unchanged.

Tests (`tests/evaluation/test_track_record_845.py`): a judged all-inside cell gets `bound`, `all_or_none` and `target_in_interval` from the bound; a few-scored all-inside cell keeps `all_inside` and no bound; a surer-than-perfect cell gets the note; `differs_from_others` follows the bound; the golden output changes by these fields and notes only.

**Step 4. Results on the snapshot.** Restore `warren-20261210T104556Z` (`CLAUDE.md`, "Data on cloud runs") and check runs reproduce. For the eight companies' newest runs (`run_ranges`) and their track records on the newest month, a table of every cell that gains or changes `bound`: company, pool, item, k, quarters off, row share, bootstrap interval, the read interval, `target_in_interval` before and after, `target_in_blocks`. Exit: the table below; `python -m domains.analysis reproduce --all` passes.

## Results

dec.13.2026, snapshot `warren-20261210T104556Z` (schema 27), the newest run of each of the eight companies (`run_ranges` with the scaled range) and each company's track record on the default date (`track_record`, scaled on). Script kept outside the repo; it reads the database read-only.

**`run_ranges`, company cells read at the edge (7 of the eight runs' cells):**

| Run | Pool | Item | k | Row share | Resampled | Read | Reason | 80% inside, before / after | Blocks of four: 80% inside |
|---|---|---|---|---|---|---|---|---|---|
| MSFT 2026-10-30 | pooled | revenue | 24 | 100% | 100–100% | 88.3–100% | all or none | no / no | yes |
| PG 2026-10-30 | pooled | revenue | 24 | 100% | 100–100% | 88.3–100% | all or none | no / no | yes |
| WMT 2026-10-30 | pooled | revenue | 23 | 100% | 100–100% | 87.8–100% | all or none | no / no | yes |
| WMT 2026-10-30 | pooled | EBIT | 23 | 100% | 100–100% | 87.8–100% | all or none | no / no | yes |
| CAT 2026-10-30 | pooled | EBIT | 23 | 99.6% | 98.9–100% | 87.8–100% | surer than perfect | no / no | – |
| MSFT 2026-10-30 | pooled | EBIT | 24 | 94.3% | 88.8–98.5% | 88.3–98.5% | surer than perfect | no / no | – |
| MSFT 2026-10-30 | scaled | EBIT | 24 | 96.6% | 92.9–99.3% | 88.3–99.3% | surer than perfect | no / no | – |

The four all-or-none cells and their k are the ones #168 reported (same bounds). Three cells with misses read surer than a perfect record before; Caterpillar's EBIT (one miss, resampled low 98.9%) is the S1 case on real data. No `target_in_interval` flips: every read low end stays above 80%. Counted the cautious way (blocks of four), 80% is not ruled out on any of the four all-or-none cells.

**`track_record`:** 28 range cells gain `bound`, on Caterpillar, Coca-Cola (scaled revenue, quarter 1), Microsoft, P&G and Walmart: 27 all inside (k = 20–24, read lows 86.1–88.3%, so their note is now `all_or_none` instead of `all_inside`), and one surer than perfect (Microsoft scaled EBIT, all horizons, 94.4%, resampled 89.2–98.9%, read 88.3–98.9%). No `target_in_interval` flips (before, every one was False against [1, 1] or a resampled low above 80%; after, every read low is above 80%).

## Alternatives considered

- **An exact bound on whole quarters when one quarter is off** (the first draft). It bounds a different quantity (the share of quarters with every forecast inside, below the row share shown), and with a cut at one quarter off it moved the inversion to one off against two off (analyst blocker 1, Walmart and Coca-Cola's scaled cells). Replaced by the floor on the row-share interval.
- **Judge on blocks (⌈k/4⌉) instead of k.** Overstates dependence for adjacent quarters and understates it for common shocks; reported as a sensitivity instead.
- **An effective sample size from the observed autocorrelation** (Bayley & Hammersley 1946). Needs misses to estimate a correlation, and an all-inside record has none.
- **Kupiec and Christoffersen tests on every cell, with a dependence adjustment** (practice in risk-model backtesting: Kupiec 1995; Christoffersen 1998; the Basel traffic light, BCBS 1996). The right long-term frame for every cell, not only the edges; a larger change to every verdict, left for a backlog issue.

## Files to change

`domains/evaluation/ranges_report.py`, `domains/evaluation/run_ranges.py`, `domains/evaluation/track_record.py`, `domains/analysis/coded.py` (`RANGE_NOTE_CODES`), tests under `tests/evaluation/` (new files and the goldens), `docs/versions.md`, `docs/team-sync.md`.

## Product impact

Serves brief Q5 (the forecast and how often its range held). Added: the note `surer_than_perfect`; params `n_blocks` and `target_in_blocks` on `all_or_none`; `bound` on `track_record`'s range cells. Changed: a `run_ranges` cell whose bootstrap read surer than a perfect record now has `bound`, and its `target_in_interval` and `differs_from_all` read it; on `track_record`, judged cells read the same rule, and a judged all-inside cell's note is `all_or_none`, not `all_inside`. Nothing removed or renamed. The answer screen (#847 item 1, on the F2 branch) shows "al menos X%" from `bound`; it should do the same for `surer_than_perfect`, and can show `target_in_blocks` as a yes or no. A front-end issue follows the merge.

## Review

- **Explainer.** B1 (the omission formula): fixed, (1 − 1/k)^k. B2 (two definitions of k): Step 1 names the scored clusters and Step 4 checks it on the snapshot. B3 (the bound reaches beyond the edge): the rule now changes a cell only where the bootstrap reads surer than a perfect record. Ideas I1–I11 answered by the rewrite (one rule for any count off; the outside side written; the branch of the clause named; one public note builder; the judged state passed to `_many_inside`; the snapshot named).
- **Analyst**, NO-GO on the first draft. Blocker 1 (the inversion moves to one off against two): accepted; the floor on the bootstrap's low end holds for any count off. Blocker 2 (the formula): fixed. Idea 3 (two estimands): gone with the rewrite. Idea 4 (the cautious figure alarms): the note carries a yes or no. Idea 5 (Kupiec, Christoffersen, Basel): under Alternatives. Idea 6 (a table of edge cells): Step 4.
- **Analyst re-review**, GO: blocker 1 resolved (Coca-Cola's one-off scaled revenue now reads 86.7% against Walmart's two-off 83.5%; no cutoff on the count, so the inversion cannot move). Ideas taken: a property test that one more quarter off never raises the read low end (`test_one_more_quarter_off_never_raises_the_read_low_end`); the note says the other end is still the resampled one; Step 4 checks k on the firing cells (unchanged).
- **Professor**, accept. Idea 1 (wording on dependence): taken, "a cautious sensitivity". Idea 2 (split the sentence, say the low end is a 95% one-sided limit): taken in Step 1 and in the notes. Idea 3 (estimand): moot with the rewrite. Idea 4 (keep `target_in_blocks` informational): it feeds no other field. Idea 5 (cite Clopper–Pearson and Künsch in docstrings): taken.
- **Product lead:** not run before the merge; the *Product impact* section went to the front-end team as issue #861.
- **Gatekeeper**, GO on PR #860 (4,153 passed, 10 skipped; ruff clean; CI green; the two changed tests stricter; the golden file only gains `"bound": null`). Ideas filed as #862 (keyword arguments for `RangeCell`, pin `edge.k` to `n_clusters`, a Kupiec and Christoffersen frame) and #861 (front-end).
