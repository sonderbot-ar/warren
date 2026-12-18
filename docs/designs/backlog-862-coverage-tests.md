# Backlog #862 item 3: do the ranges' misses come at the right rate, and do they cluster?

Issue: https://github.com/sonderbot-ar/warren/issues/862 · Branch `backlog-862-coverage-tests` · Follows v0.10.163 (`docs/designs/backlog-862-range-cells.md`, items 1 and 2).

## Problem

Every range verdict Warren gives today reads one number: the share of reported quarters that fell inside p10–p90. The app's cells (`run_ranges.verdict`, `track_record.range_cell`) call a company's range `held` when that share is between 65% and 95%; M9's report adds a cluster bootstrap interval for all companies together. Two things go unread:

1. **Is the share far enough from 80% to say so?** A company has about 23 scored quarters since 2021. With 23 quarters, 15 inside (65%) is not clearly different from 80%, and 22 inside (96%) may not be either. The 65–95% band was fixed in M9 as a rule of thumb, not a test.
2. **Do the misses come in runs?** A range that misses five quarters in a row and then never again has the same share as one whose misses are spread out, but it says something different: after a miss, the next quarter is likely a miss too, so the range is too narrow exactly when it matters. v0.10.118 found one-way miss streaks of the forecast itself; whether the *range* misses in runs has never been measured.

The analyst's idea in the #845 design review: the textbook frame for both is Kupiec's (1995) test of the miss rate and Christoffersen's (1998) test of independence and of conditional coverage, the tests banks use to backtest value-at-risk bands (the Basel traffic light, BCBS 1996, is the one-sided regulatory form of Kupiec's count).

Changing the verdict the app shows would change what students see, which goes through the front-end team and, as a new rule for every cell, the owner. So this item does not change any verdict. It **measures**, on the stored ranges, what the frame would say next to the 65–95% rule, with every rule fixed here before any result is seen. The Results then say whether the frame disagrees with today's verdicts often enough to put it to the front-end team and the owner.

Information only: no verdict, range, stored row, note or shown number changes.

## The question, fixed before results

**The rows.** The newest stored range build (`--build` to pick another), M9's rolling test rows (`ranges_report.rolling`: origins from 2021-01-01, variant `baseline`), status `ok` (a range and a reported actual), each pool (`pooled`, `own`, `scaled`; `pooled` is the range the app shows and the only one judged). Origins are monthly, so one target quarter is scored from up to three origins with the same forecast; rows are reduced to one per company, target quarter, horizon, pool and item, the earliest origin's (`track_record.dedup_scored`, the track record's own reduction). Change-of-basis quarters stay in, as in M9's rolling test (#265 is the like-for-like question).

**The hit.** A row is a *miss* when the actual is below p10 or above p90 (the ends count as inside, as M8 and M9). Under a correct range the miss rate is 20%, 10% on each side.

**The sequence.** For one company, item and horizon, the rows ordered by the target quarter (`harness.parse_label`). Two rows are *consecutive* when their fiscal quarters are adjacent (`math_engine.step_quarter`); a missing quarter breaks the chain, and no transition is counted across it.

**Judged: horizon 1** (the forecast made one quarter ahead). Each target quarter there has its own origin, and no two horizon-1 forecasts share a quarter of unknown future, so the textbook tests apply as written. One cell per pool, item and company: 16 judged cells on `pooled`.

1. **Miss rate (Kupiec 1995, proportion of failures).** x misses of n rows. Kupiec's likelihood ratio LR_uc = −2 ln[0.2^x 0.8^(n−x) / (π̂^x (1 − π̂)^(n−x))], π̂ = x / n, is reported with its χ²(1) p-value; the **judged p-value is the exact two-sided binomial test** of x against Binomial(n, 0.2) (sum of the probabilities of every count no more likely than x, with a relative tolerance of 1e-7), because χ²(1) is poor at n ≈ 23 (Kupiec's own power tables start at 250 days).
2. **Independence (Christoffersen 1998).** From the consecutive pairs: n00, n01, n10, n11 (from inside or miss to inside or miss). LR_ind = −2 ln[L(π) / L(π0, π1)] with π0 = n01 / (n00 + n01), π1 = n11 / (n10 + n11), π = (n01 + n11) / (all pairs), 0 · ln 0 = 0. The χ²(1) p-value is reported; the **judged p-value is a permutation test** (Dufour 2006, Monte Carlo tests): the company's hits are shuffled over its own quarters 10,000 times (gaps where they are), LR_ind recomputed, p = (1 + #{LR* ≥ LR}) / 10,001. It conditions on the number of misses, so it tests the order alone. A cell with no miss, no inside row, or no pair from a miss (n10 + n11 = 0) and no pair into one gets `untestable`, not a pass.
3. **Conditional coverage (Christoffersen 1998).** LR_cc = LR_uc + LR_ind, reported with its χ²(2) p-value and a Monte Carlo p-value from 10,000 sequences of independent Bernoulli(0.2) misses on the cell's own quarters and gaps (Christoffersen & Pelletier 2004 use the same simulation for small samples). Reported, not judged: it repeats 1 and 2 jointly.

Every random draw uses `backtest.BOOTSTRAP_SEED` through `numpy.random.PCG64`, one generator per cell seeded from the seed and the cell's key, so a cell's p-value does not depend on which other cells ran.

**The frame's verdict per cell (α = 0.10, the level of M9's 90% intervals):**

- `too_narrow` when the exact miss-rate p < 0.10 and the miss share is above 20%; `too_wide` when p < 0.10 and it is below 20%;
- `clustered` when the permutation p < 0.10 and π1 > π0 (misses follow misses); `alternating` when p < 0.10 and π1 < π0;
- `held` when neither is rejected; both codes when both are.

**Compared with** the app's verdict on the same deduplicated horizon-1 rows (`run_ranges.verdict`: share inside below 65% `too_narrow`, above 95% `too_wide`, else `held`): a cross-table of the 16 pooled cells, and the cells where the two disagree, by name.

**The gate, fixed before results.** The Results recommend putting the frame to the front-end team and the owner (a decision card: it would change every range verdict students see) when **either**:

- (a) the miss-rate verdict disagrees with the 65–95% verdict on **3 or more** of the 16 pooled cells, or
- (b) **4 or more** of the 16 pooled cells are `clustered`. If the 16 cells were independent and no range clustered, 4 or more rejections at 10% would come about 7% of the time (Binomial(16, 0.1)); the cells are not independent (one pooled range, shared calendar quarters), which the Results state beside the count.

Otherwise the Results say the 65–95% rule and the frame agree well enough at Warren's sample size, and item 3 closes with the numbers.

**Also reported, not judged:**

- The same three tests on `own` and `scaled` (the scaled range is #785's candidate for the shown one).
- Each side apart: below p10 and above p90 counts against Binomial(n, 0.1), exact two-sided p, so a range that misses only upward is visible.
- **Horizons 2 to 4, with the overlap handled (Diebold, Gunther & Tay 1998).** An h-quarter-ahead forecast made each quarter shares h − 1 quarters of unknown future with the next one, so its misses are correlated by construction and Kupiec's binomial is too sure. The rows are split into h subsequences by the target quarter's position modulo h (consecutive rows of a subsequence are h quarters apart, so their forecasts do not overlap); the exact miss-rate test runs on each, and the cell's p is the Bonferroni min(1, h · min p). No independence test at h ≥ 2 (about 6 to 11 rows per subsequence).
- **All companies together, per item and horizon:** the counts and the share, beside M9's cluster bootstrap interval on the same rows (`ranges_report.cluster_bootstrap`). No new test: the companies' misses share calendar quarters, so a pooled Kupiec count would be too sure.
- The Holm-adjusted p-values over the 16 judged cells, per test, so a reader can see which rejections survive a family-wise reading.
- **Power at n:** for each judged cell's n, the smallest and largest inside counts the exact test would not reject, as shares ("with 23 quarters, anything from 61% to 91% inside passes"), so a `held` is read as "not ruled out", not "shown fine".

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor in parallel, and the product lead on *Product impact*. Exit: review recorded below, changes made.

**Step 1. The tests** (`domains/evaluation/coverage_tests.py`: `binom_two_sided`, `kupiec`, `transitions`, `christoffersen`, `permutation_p`, `cc_monte_carlo_p`, `subsequences`, `acceptance_region`, `holm`, `cell_verdict`, `run_tests`, `render`; `python -m domains.evaluation ranges coverage-tests [--build B] [--out FILE]`). Tests on synthetic sequences: the exact binomial p matches hand values (n = 10, x = 2 gives 1.0; x = 0 of n = 20 gives P(0) + P(X ≥ 9), the counts no more likely than 0); LR_uc is 0 at π̂ = 0.2 and matches Kupiec's formula on a hand case; the transitions skip a gap; LR_ind is 0 when π0 = π1 and matches a hand-computed case; the permutation p of a perfect run (all misses together) on 20 quarters is small and of an alternating sequence flags `alternating`; `untestable` with no miss or no pair; the Monte Carlo p is reproducible from the seed and independent of the order cells run in; the modulo-h split keeps rows h quarters apart and Bonferroni caps at 1; the acceptance region at n = 23 matches a hand count; Holm on a hand list; the verdict codes on each branch; a CLI smoke test on a hand-made database. Exit: ruff, format, mypy and pytest green.

**Step 2. Real run** on the restored snapshot. Exit: results written below whichever way they fall, posted on #862. If the gate is met, a decision card to the owner with a recommendation; otherwise item 3 closes with the numbers.

## Alternatives considered

- **Replace the 65–95% verdict now.** Changes every range verdict students see; a front-end and owner decision, not worth asking before the evidence.
- **The Basel traffic light as the verdict.** It is one-sided (too many exceptions only) and calibrated for a 99% band on 250 days; Warren's band is 80% two-sided on about 23 quarters, where a too-wide range is a real failure too.
- **χ² p-values as the judged ones.** Kupiec and Christoffersen derive them for long samples; at n ≈ 23 the exact binomial and the permutation test keep the stated level (Christoffersen & Pelletier 2004; Dufour 2006).
- **Christoffersen's test on every horizon, adjusting for overlap with a HAC variance.** With 6 to 11 rows per non-overlapping subsequence there is no power; the miss-rate test with the Diebold–Gunther–Tay split is reported instead.
- **Duration-based tests (Christoffersen & Pelletier 2004)** look at the time between misses; with a handful of misses per company they have even less to go on.
- **Dropping change-of-basis quarters.** v0.10.114 found that dropping them makes the scaled range worse; the frame reads the same rows as M9's rolling test so the two compare directly.

## Files to change

- `domains/evaluation/coverage_tests.py` (new), `domains/evaluation/__main__.py` (the command).
- `tests/evaluation/test_coverage_tests.py` (new).
- This doc; `docs/versions.md`, `docs/team-sync.md` after the merge.

## Product impact

None on screen: no call, field, code, text or number the app reads changes, and nothing is stored. Brief Q5 (how sure is this range) and Q6 (the track record) are the questions the frame would later serve: if the gate is met, the front-end team is asked, through a `front-end` issue and the owner's card, whether a cell's verdict should read the tests ("not ruled out at 80%" instead of a share band) and how to say "the misses come in runs" in Spanish.

## Results

(Step 2.)

## Design review

(Step 0.)

## PR review

(After the PR.)
