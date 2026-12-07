# Backlog #492: the first answer's track record, without sorting the samples

Issue: https://github.com/sonderbot-ar/warren/issues/492 · Branch `backlog-492-percentiles` · Version v0.10.107 when merged.

## Problem

Every answer on the first screen shows how often Warren's ranges held so far (the track record). Since #477 item 2 (v0.10.17) its rows are kept once a process has built them, but the first build in a fresh process (a cold app start) still took about 4.4 s on the nov.19 snapshot, 3.9 s on the dec.01 snapshot today. The build makes the baseline range of every scored origin since 2021: 560 origins, two pools, four quarters, revenue and EBIT, each a p10/p50/p90 over 10,000 resampled misses, and each row's forecast as the median of the same 10,000 samples. Profiling put most of it in numpy's partition (`np.percentile` and `np.median` on 10,000 values, about 18,000 calls).

The issue lists three options: warm the build at app start (front-end), compute the same order statistics another way, or store the rows. This doc takes option 2, as the issue frames it: same digits, or nothing.

## Why it can be done without changing a digit

On the baseline, every sample of one quarter is the same forecast, so sample *i* is a fixed function of the miss drawn for it: revenue `F · exp(e)`, EBIT `F_ebit + e_ebit · |revenue|`. The 10,000 samples therefore take at most as many distinct values as there are misses in the pool (20 to about 600), each repeated as often as its miss was drawn. Sorted, they are the pool's values in order, each repeated by its draw count. Any order statistic (the k-th smallest sample) is read from the cumulative counts, after sorting only the pool's values.

numpy's default percentile (linear, Hyndman and Fan type 7) takes the two order statistics around the index (n − 1)·q/100 and blends them with its own formula (`_lerp` in numpy 2.4: `a + (b − a)·t`, and `b − (b − a)·(1 − t)` when the weight t is 0.5 or more). Using the same two order statistics and the same arithmetic in the same order gives the same float, bit for bit.

The median of n copies of one number c is c (numpy returns c, or (c + c)/2 for an even n, which is c again unless c + c overflows).

## What changes

`domains/evaluation/ranges.py`, two helpers used by `ranges` and `subject_rows`:

1. **`draw_percentiles(x, idx, pool_size)`** replaces `np.percentile(x, PERCENTILES)`. It first proves the shortcut applies: one value per pool item, checked bit for bit (`x` viewed as 64-bit integers equals the per-item values spread back over `idx`). If not (shocked samples, which differ within a pool item), or if a value is not finite, or a value is zero (a sort may put −0.0 and +0.0 either way), it calls `np.percentile` itself. Otherwise it sorts the pool's values, takes the cumulative draw counts, finds the two order statistics per percentile with a binary search, and blends them as numpy does.
2. **`sample_median(x)`** replaces `np.median` for a row's forecast. When every sample has the same bits, is finite, not zero and below 1e300 in size, it returns that number; otherwise `np.median`.

No number, row, field, code or output changes. Shocked ranges (a simulation's samples, M9 case variants) take numpy's path as before.

## Plan

**Step 0. Profile and this doc.** Exit: the time placed (above).

**Step 1. The two helpers, and their tests** (`tests/evaluation/test_range_percentiles.py`). Hypothesis draws pools, sample counts from 1 to 400, seeds and percentile lists anywhere in 0–100, builds samples as `ranges` does, and compares the helper's floats with `np.percentile`'s by their bits (300 examples); the same at 10,000 samples with pools of 20 to 600 misses (40 examples); pool items that share a value and items never drawn; shocked samples, a zero of either sign and values not finite go to numpy (checked by counting the calls) and still match; `ranges` on a baseline equals the old `np.percentile` call on the full samples; the median helper equals `np.median` bit for bit for repeated numbers from 5e-324 to 1e299 and n of 1, 2, 9,999 and 10,000, and for anything else. A mutation check: dropping the "from the far end" branch of the blend fails the random-draw test. Exit: tests green; ruff clean.

**Step 2. Real check** on the dec.01.2026 snapshot (schema 25), in two separate processes, `main` and this branch, each cold: every scored origin's track-record rows (`scored_origin_rows` as of 2026-12-01, 8,282 rows) and `run_ranges` for the eight companies' 2026-10-30 runs, dumped to JSON with sorted keys (Python writes the shortest text that reads back as the same float, so equal text means equal bits) and compared byte for byte. And `ranges reproduce` on the stored build `ranges_2026-11-25_1`. Exit: the dumps are identical, and the stored build reproduces.

## Results (dec.07.2026, 4-CPU cloud machine, dec.01 snapshot)

- **Same numbers.** The two dumps (4.27 MB each) are byte-identical. `ranges reproduce --build ranges_2026-11-25_1`: OK, 5,496 misses and 15,664 ranges checked (this includes the case variants, which take numpy's path).
- **Faster.** The cold track-record build went from 3.85 s to 1.89 s (2.35 s with the percentiles alone, then 1.89 s with the median too). A warm `run_ranges` is unchanged, about 0.7 to 1.3 s; that time is the change-of-basis count on the run's company (`basis_flags`), which this change does not touch.
- **What is left of the 1.9 s.** Python around the numpy calls (selecting each origin's known misses, `known`, 0.34 s; building the miss arrays per pool; the helper's own small calls, about 0.5 s). None of it is a sort, and a faster version would mean restructuring `ranges` per origin, which is not worth it for a once-per-process cost the app can also hide by warming at start.

## Alternatives considered

- **Warm the build at app start** (option 1). Still useful and front-end's to take; it hides the cost instead of removing it, and it does not help the command line or the backtest.
- **Store the kept rows in the database** (option 3). Rejected as in #477: a cache table tied to every miss and the code version is a new piece of state for `reproduce` to vouch for.
- **Compute each pool value once and skip the 10,000-sample arithmetic too.** Would also save the gather and exponentials (about 30 µs a quarter, small), but then the shortcut's values would come from numpy's exponential on a different array length, which is not promised to give the same last bit; computing on the full samples, as before, and reading one sample per pool item keeps every value the one the old code sorted.
- **A partial sort (`np.partition`) at only the needed positions.** That is what numpy already does.

## Files

`domains/evaluation/ranges.py`, `tests/evaluation/test_range_percentiles.py`, `docs/designs/backlog-492-percentiles.md`, then `docs/versions.md`, `docs/team-sync.md`.

## Product impact

Serves every brief question whose answer shows a range and its track record (Q3, Q4, Q5, Q8): the first answer after the app starts waits about 2 s less for the track record (about 1.9 s instead of 3.9 s on today's data). No output, field, code or name is added, renamed or removed. For the front-end team: warming the track record at start (the #492 option 1, one `run_ranges` call on a recent stored run while *Inicio* shows) still saves the remaining 1.9 s if wanted.

## Reviews

(below, after the design review)
