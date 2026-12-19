# Backlog #862 item 3: do the ranges' misses come at the right rate, and do they come in runs?

Issue: https://github.com/sonderbot-ar/warren/issues/862 · Branch `backlog-862-coverage-tests` · Follows v0.10.163 (`docs/designs/backlog-862-range-cells.md`, items 1 and 2).

## Problem

Every range verdict Warren gives today reads one number: the share of reported quarters that fell inside p10–p90. The app's cells (`run_ranges.verdict`, `track_record.range_cell`) call a company's range `held` when that share is between 65% and 95% (`ranges_report.COMPANY_BAND`); M9's report adds a cluster bootstrap interval for all companies together. Two questions go unanswered:

1. **Is the 65–95% band a fair test of "about 80%"?** It was fixed in M9 as a rule of thumb. A company has about 23 scored horizon-1 quarters since 2021.
2. **Do the misses come in runs?** A range that misses five quarters in a row and then never again has the same share as one whose misses are spread out, but it says something different: after a miss, the next quarter is likely a miss too, so the range is too narrow exactly when it matters. v0.10.118 found one-way streaks of the forecast's own misses; whether the *range* misses in runs has never been measured.

The textbook frame for interval forecasts is Christoffersen (1998, "Evaluating Interval Forecasts"): the miss rate (unconditional coverage, Kupiec 1995's proportion-of-failures test) and the independence of misses, together conditional coverage. It is also how banks backtest value-at-risk bands (the Basel traffic light, BCBS 1996, is the one-sided regulatory form of Kupiec's count). The analyst proposed it in the #845 design review.

Changing the verdict the app shows would change what students see, which goes through the front-end team and, as a new rule for every cell, the owner. So this item changes no verdict. It **measures**, on the stored ranges, what the frame says next to today's rule, with every rule fixed here before any result is seen.

Information only: no verdict, range, stored row, note or shown number changes.

## What is known before any result

**The miss-rate test and the 65–95% band agree at Warren's sample size.** With the exact two-sided binomial test of the miss count against Binomial(n, 0.2) at α = 0.10 (defined below), the miss counts not rejected are 2 to 8 at both n = 23 and n = 24: 15 to 21 inside of 23 (65.2% to 91.3%) and 16 to 22 of 24 (66.7% to 91.7%). 14 of 23 inside (60.9%) gives p = 0.033 and 22 of 23 (95.7%) p = 0.067. At these n no count falls where the two rules could differ (between 91.3% and 95%, or just under 65%), so on horizon-1 cells the miss-rate test and the app's verdict give the same answer at every possible count (analyst and professor, design review; checked by a test in Step 1). That is a finding about the rule, not a result about the ranges: **the 65–95% band is, at about 23 quarters, Kupiec's exact test at the 10% level.** It is stated now so that an agreement in the Results is not read as new evidence for the band. The Results add the table of n from 10 to 40 where the two differ.

So the judged question is the second one: **do the misses come in runs?**

## The question, fixed before results

**The build.** The newest stored range build (`scaled_ranges.latest_build`, the one `scaled-test` uses; today `ranges_2026-12-10_1`), or `--build`.

**The rows.** Origin rows of that build, variant `baseline`, each pool (`pooled`, `own`, `scaled`; `pooled` is the range the app shows and the only one judged). Origins are monthly, so one target quarter is scored from up to three origins whose forecast is the same; rows are reduced to one per company, target quarter, horizon, pool and item, **the earliest origin's over all origins** (`track_record.dedup_scored`, the track record's own reduction), and only then is M9's rolling start applied: a target quarter is kept when its earliest origin is dated 2021-01-01 (`ranges.ROLLING_FROM`) or later. (Cutting first would keep, for six companies, a first quarter "forecast" on 2021-01-01 after it had ended; analyst, design review.) Kept rows need status `ok` (a range and a reported actual). Change-of-basis quarters stay in, as in M9's rolling test (#265 is the like-for-like question). The companies are the eight of the Phase 1 universe; with two items that is **16 judged cells** on `pooled`.

**The hit.** A row is a *miss* when the actual is below p10 or above p90 (the ends count as inside, as M8 and M9). Under a correct range the miss rate is 20%, 10% on each side.

**The sequence.** For one pool, company, item and horizon 1: the rows ordered by target quarter (`harness.parse_label`, fiscal labels, so Walmart's January year end and Apple's 52/53-week years chain correctly). Two rows are *consecutive* when their fiscal quarters are adjacent (`math_engine.step_quarter`); a missing quarter breaks the chain, and no pair is counted across it. On the snapshot there are no gaps at horizon 1 (analyst), but the rule holds for any build.

**Judged: horizon 1** (the forecast made one quarter ahead). Each target quarter has its own origins, and no two horizon-1 forecasts share a quarter of unknown future, so the tests apply as written (Christoffersen 1998).

1. **Miss rate (Kupiec 1995).** x misses of n rows. Reported: the share inside, LR_uc = −2 ln[0.2^x 0.8^(n−x) / (π̂^x (1 − π̂)^(n−x))] with π̂ = x / n, and the **exact two-sided binomial p**: the sum of P(X = k) under Binomial(n, 0.2) over every k with P(X = k) ≤ P(X = x) · (1 + 1e-7), the minimum-likelihood rule (as `scipy.stats.binomtest`). Below p10 and above p90 also each against Binomial(n, 0.1), so a range that misses only one way is visible. Not judged (see above).
2. **Independence (Christoffersen 1998).** Over the consecutive pairs, counts n_ab of a pair whose earlier quarter is a (0 inside, 1 miss) and later one b. π0 = n01 / (n00 + n01), the chance of a miss after an inside quarter; π1 = n11 / (n10 + n11), the chance of a miss after a miss; π = (n01 + n11) / (all pairs). LR_ind = −2 [ln L(π) − ln L(π0, π1)], with L(p) over the pairs' later quarters, 0 · ln 0 = 0, and a group with no pairs (n10 + n11 = 0, when no miss has a next quarter) leaving its terms out rather than reading 0/0. The **judged p is a permutation test**: the cell's hits are shuffled over its present quarters (the gaps stay where they are, so the number of misses, n and the pairs' positions are kept), LR_ind recomputed, 10,000 times; p = (1 + #{LR* ≥ LR}) / 10,001. Conditioning on the number of misses makes it exact under independent misses, whatever their rate, because that count is sufficient for the rate (Lehmann & Romano, *Testing Statistical Hypotheses*, ch. 4–5; Monte Carlo p-values as in Dufour 2006). The χ²(1) p is reported beside it, not judged.
3. **The smallest attainable p.** With few misses a run cannot be told from chance: with one miss there is no pair of misses at all, and with two misses on 23 quarters an adjacent pair in the middle gives p = 22/253 ≈ 0.087 (the professor's count), and only a pair at the very start or end, where π0 = 0 or π1 = 1, reaches 2/253 ≈ 0.008 (found building Step 1; a short-sample edge effect the Results must name when it decides a cell). Each cell reports the smallest p its permutation distribution can reach; when that is above 0.10 the cell's independence verdict is `cannot_tell`, never a pass.

Every random draw uses `numpy.random.PCG64` seeded by `numpy.random.SeedSequence([backtest.BOOTSTRAP_SEED, crc32("<pool>|<item>|<ticker>")])`, so a cell's p does not depend on which other cells ran. The smallest attainable p is computed exactly by enumerating the C(n, min(x, n − x)) arrangements (LR_ind is the same with misses and insides swapped) when there are at most 2,000,000, which covers every n up to 23 and every real cell today (C(24, 12) = 2,704,156 is above it, so a 24-quarter cell with 12 misses would show `n/a`; the limit needs a look as the record grows); above that it is not computed (`n/a`) and the cell is never `cannot_tell`.

**The frame's verdict per cell, at α = 0.10** (the level of M9's 90% intervals):

- miss rate: `too_narrow` when the exact p < 0.10 and the miss share is above 20%, `too_wide` when below, else `held`;
- runs: `in_runs` when the permutation p < 0.10 and π1 > π0 (a miss makes the next one likelier), `rarely_repeat` when p < 0.10 and π1 < π0, `cannot_tell` when the smallest attainable p is above 0.10, else `no_runs`.

**Compared with** the app's verdict on the same rows (`run_ranges.verdict`) in a cross-table, as a check of the coincidence above. The app's headline cell pools horizons 1 to 4 (`track_record.HEADLINE_CELL`, `run_ranges` `horizons_pooled`); that verdict is shown beside each company's horizon-1 one, so the reader sees what a student sees, but the frame does not judge it (overlapping horizons; below).

**The gate, fixed before results.** The Results recommend a decision card to the owner, with a `front-end` issue for how the screens would say it, when **4 or more of the 16 pooled cells are `in_runs`**. Cells marked `cannot_tell` count as not `in_runs`. If the 16 cells were independent and no range missed in runs, 4 or more rejections at 10% would come about 7% of the time (Binomial(16, 0.1): 1 − 0.932); the cells are not independent (one pooled range, shared calendar quarters), which the Results state beside the count. Otherwise the Results say that the stored ranges show no runs Warren's sample can detect, give the power, and item 3 closes.

**Also reported, not judged:**

- The same on `own` and `scaled` (the scaled range is #785's candidate for the shown one).
- For each `in_runs` cell, the quarters of each run of two or more consecutive misses, and the counts in words ("after a miss, the next quarter also missed 3 of 5 times; after an inside quarter, 2 of 17").
- All companies together per pool and item: counts and share at horizon 1 beside M9's cluster bootstrap interval on the same rows (`ranges_report.cluster_bootstrap`). No new test: the companies share calendar quarters, so a pooled count would be too sure.
- The table of n (10 to 40) at which the exact test's accepted shares differ from 65–95%.

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor in parallel, and the product lead on *Product impact*. Exit: review recorded below, changes made.

**Step 1. The tests** (`domains/evaluation/coverage_tests.py`: `binom_two_sided`, `accepted_misses`, `kupiec_lr`, `rows_for_test`, `sequences`, `transitions`, `lr_ind`, `permutation_p`, `smallest_p`, `cell`, `run_tests`, `render`; `python -m domains.evaluation ranges coverage-tests [--build B] [--out FILE]`). Tests on synthetic data: the exact binomial p matches hand values (n = 10, x = 2 gives 1.0; x = 0 of 20 gives P(0) + P(X ≥ 9)) and the accepted misses at n = 23 and 24 are 2 to 8; at n = 23 and 24 the miss-rate verdict equals `run_ranges.verdict` for every count; LR_uc is 0 at π̂ = 0.2 and matches a hand case; dedup runs before the 2021 cut (a quarter first forecast in December 2020 is dropped, not kept from a January origin); transitions skip a gap; LR_ind is 0 when π0 = π1, matches a hand case, and is finite when the only miss is the last quarter; a run of misses on 20 quarters gives `in_runs` and an alternating sequence `rarely_repeat`; one miss gives `cannot_tell`; the smallest attainable p with two misses on 23 is 22/253; the permutation p is the same whatever order cells run in, and reproducible from the seed; a CLI smoke test on a hand-made database. Exit: ruff, format, mypy and pytest green.

**Step 2. Real run** on the restored snapshot. Exit: results written below whichever way they fall, posted on #862. If the gate is met, a decision card to the owner with a recommendation; otherwise item 3 closes with the numbers.

## Alternatives considered

- **Replace the 65–95% verdict now.** Changes what students see; a front-end and owner decision, and at about 23 quarters the miss-rate half of the frame gives the same verdicts anyway.
- **Judge the miss rate too, with a gate on disagreements.** The first draft did; the design review showed it cannot disagree at n = 23–24, so such a gate could never be met. Dropped before any result.
- **The Basel traffic light.** One-sided (too many exceptions only), calibrated for a 99% band on 250 days; Warren's band is 80% two-sided on about 23 quarters, where too wide is a failure too.
- **χ² p-values as the judged ones.** Derived for long samples; at n ≈ 23 the exact binomial and the permutation test keep the stated level (Christoffersen & Pelletier 2004 simulate for the same reason).
- **Conditional coverage by Monte Carlo and horizons 2–4 split by the Diebold, Gunther & Tay (1998) rule.** In the first draft. Conditional coverage repeats tests 1 and 2 jointly, and the h = 4 subsequences have about 5 rows each, where even zero misses gives p ≈ 0.59 before a Bonferroni factor of 4 (analyst, professor). Left out; filed as a follow-up only if the gate is met.
- **Duration-based tests (Christoffersen & Pelletier 2004)** on the time between misses: with four or five misses per company they have even less to go on.
- **Holm-adjusted p-values over the 16 cells** (Holm 1979). With a count-based gate fixed in advance they add a second reading of the same thing; left out.
- **Dropping change-of-basis quarters.** v0.10.114 found that dropping them makes the scaled range worse; the frame reads M9's rows so the two compare directly.

## Files to change

- `domains/evaluation/coverage_tests.py` (new), `domains/evaluation/__main__.py` (the command).
- `tests/evaluation/test_coverage_tests.py` (new).
- This doc; `docs/versions.md`, `docs/team-sync.md` after the merge.

## Product impact

None on screen: no call, field, code, text or number the app reads changes, and nothing is stored. Brief Q5 (how sure is this range; revenue on the pooled range) and Q6 (the track record, each item and horizon) are the questions the frame would later serve. Two things for the front-end team come out of it whichever way the Results fall: (1) the brief may say, in a lesson, that "between 65% and 95%" is not a rule of thumb but, at about 23 quarters, the fair test of "8 de cada 10 veces"; (2) a `held` means "no se puede descartar", not "comprobado". (3) The 65–95% band matches the fair test only at some sizes (23 to 25 quarters today); from about 26 quarters it accepts shares the exact test rejects (Results), so the band will need a look when the record grows, an engine question first. If the gate is met, the card and a `front-end` issue ask how to say "the misses come in runs" in Spanish and whether to mark the run's quarters on the per-quarter strip (#847). The frame's horizon-1 verdicts never contradict the `all_or_none` sentences already on screen: an all-inside or all-outside cell has no miss or no inside quarter and gets `cannot_tell` for runs.

## Results

Run dec.18.2026 on the dec.10 snapshot, build `ranges_2026-12-10_1` (`python -m domains.evaluation ranges coverage-tests`, about 6 s). 22 to 23 horizon-1 quarters per company and item after the dedup and the 2021 cut, no gaps.

**The gate is met, just: 4 of the 16 pooled cells have misses in runs** (the gate needs 4). They are Apple revenue (5 misses; after a miss the next quarter missed 3 of 5 times, after an inside quarter 1 of 16; permutation p 0.006), Caterpillar revenue (7 misses; 4 of 6 against 2 of 15; p 0.062), Apple EBIT (2 misses, back to back; p 0.007) and Coca-Cola revenue (2 misses, back to back; p 0.009).

Read with three cautions, all visible in the report:

1. **Every flagged run starts in the test's first year.** Apple revenue FY2021Q2–Q4 (and FY2023Q1–Q2), Caterpillar revenue FY2021Q1–Q3 (and two later pairs), Apple EBIT FY2021Q2–Q3, Coca-Cola revenue FY2021Q1–Q2: the 2021 reopening, when ranges built from pre-2021 misses were too narrow for several quarters. Read after results, not judged: with fiscal 2021 left out, 1 of 16 pooled cells is `in_runs` (Caterpillar revenue, 18 quarters, p 0.03). So the runs are one shock the ranges were slow to widen for, not a habit.
2. **Two of the four rest on two misses.** Apple EBIT's and Coca-Cola revenue's runs are a single pair of back-to-back misses at the very start of the sequence, the edge case found in Step 1: a pair at an end reaches p ≈ 0.008, where the same pair in the middle would give about 0.087 and not count. Without them the count is 2.
3. **The cells are not independent.** All four runs fall in the same 2021 calendar quarters, the dependence the gate's 7% did not cover.

**The miss rate agrees with today's verdicts, as stated before results.** On the 16 pooled cells the exact test and the 65–95% band give the same verdict every time: Exxon too narrow on both items (26% and 35% inside), Microsoft (both items), Walmart (both), P&G revenue and Caterpillar EBIT too wide (100% inside), the other eight held. Across all three pools there is one disagreement, on the scaled pool: Caterpillar EBIT, 21 of 22 inside (95.5%), is `too_wide` by the band and `held` by the exact test (p 0.104), the n = 22 case of the table. The table shows the two rules give the same verdicts at only 7 of the 31 sizes from 10 to 40 quarters (15, 18, 19, 23, 24, 25 and 28); they coincide at today's 23–24 by the luck of the size and drift apart as quarters are added: at 30 quarters the exact test accepts 20 to 27 inside (66.7% to 90.0%) and the band 20 to 28 (up to 93.3%), at 40 quarters 28 to 36 against 26 to 38.

The before-results claim needs one correction: after the dedup moved before the 2021 cut (a review change), Apple and Caterpillar have 22 quarters, not 23, and at 22 the two rules differ on one count (21 inside: `held` by the exact test, `too_wide` by the band). No pooled cell has that count, so the claim holds for every pooled cell in fact, but not "at every possible count" for these two (gatekeeper).

**Exxon's misses do not come in runs; they come all the time** (15 and 17 misses of 23, both sides). Six pooled cells with no miss at all are `cannot_tell`, never a pass.

**Also reported:** on the own-history pool 5 of 16 cells are `in_runs` (Microsoft both items in FY2022Q3–FY2023Q3, Exxon revenue in 2021, Coca-Cola and Caterpillar revenue); on the scaled pool 4 (Apple both items in 2021 and 2023, Microsoft and Exxon revenue). All companies together, horizon 1: pooled 81.9% inside for revenue (M9 bootstrap 76.4% to 87.0%) and 84.6% for EBIT (80.7% to 88.4%).

**What this means.** The ranges miss at about the right rate overall, but when a shock moves a company, the pooled range takes several quarters to widen, so its misses bunch. That echoes v0.10.119's "the range learns late" reading (not met then on coverage by run position). Since the gate is met, the owner gets a decision card: whether a "the misses came in runs" reading should reach students. The recommendation is no verdict change now: the evidence is one 2021 shock and two edge-case pairs.

**The owner's choice (dec.19.2026):** keep it in the report. No verdict, note or screen changes; the check is re-run as new quarters are filed.

## Design review

Run dec.18.2026 on the first draft (commit on this branch).

- **Explainer** (7 gaps, all taken): untestable cells in the gate (now `cannot_tell`, counted as not `in_runs`); the 16 cells derived (eight Phase 1 companies, two items); the power example checked with code (it was wrong; now in *What is known before any result*); the per-cell seed spelled out; the permutation keeps n, the misses and the gaps; the modulo-h split (dropped with horizons 2–4); the default build named (`scaled_ranges.latest_build`). Ideas taken: which state π0 and π1 condition on.
- **Analyst** (NO-GO, taken): gate (a), disagreements between the miss-rate test and the 65–95% rule, could never fire: at n = 23 and 24 the exact test accepts 2 to 8 misses, exactly the counts the band accepts. Rewritten: the coincidence is stated as a finding before results and only runs are judged. Ideas taken: dedup over all origins before the 2021 cut (six companies' first quarter); the only-miss-is-last case gets a test; the headline cell (horizons pooled) is named as not judged; low power at h ≥ 2 (horizons 2–4 dropped) and the clustering test's power reported as the smallest attainable p. Confirmed on the snapshot: 23–24 consecutive horizon-1 quarters per company and item, no gaps, horizon-1 forecasts do not overlap, earliest-origin dedup matches the track record.
- **Professor** (approve after one blocker, taken): the power example (65%–91%, not 61%–91%) and the overstated "22 of 23 may not differ" (it is rejected, p = 0.067). Suggestions taken: Christoffersen 1998 as the lead citation (it is about interval forecasts); the conditional-test argument for the permutation p (Lehmann & Romano); the smallest attainable p with `cannot_tell`; conditional coverage and horizons 2–4 dropped as scope creep; "alternating" renamed `rarely_repeat`; counts in words for students; Holm left out (alternatives). Idea: `scipy.stats.binomtest` as a test reference; scipy is not a Warren dependency, so the tests use hand values from the definition instead.
- **Product lead** (one blocker, taken differently): the comparison was with a verdict students do not see first (the headline cell pools horizons). The miss-rate comparison is no longer gated, and the report shows the headline verdict beside each horizon-1 one; judging the pooled-horizon cell would need the overlap handled, which is not this item. Ideas taken: the power line in the brief's words ("no se puede descartar"), the run's quarters named, the screens each finding touches, and the `all_or_none` sentences never contradicted (*Product impact*).

## PR review

(After the PR.)
