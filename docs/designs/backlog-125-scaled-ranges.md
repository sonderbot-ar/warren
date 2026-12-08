# Backlog #125: ranges from pooled misses scaled to each company

Issue: https://github.com/sonderbot-ar/warren/issues/125 · Branch `backlog-125-scaled-ranges` · Version v0.10.113, merged dec.08.2026 (PR #784, merge `ec4e34d`; gatekeeper GO, CI green). Follow-ups in #785.

## Problem

M9's headline range (`pooled`, `domains/evaluation/ranges.py`) applies every company's past misses, as they are, to the forecast of any company. It meets 80% coverage only on average. In M9's build, revenue coverage was 100% for Microsoft, P&G and Walmart and 23.4% for Exxon (`docs/designs/m9-honest-ranges.md`, Results). Exxon's misses are a small share of the pool but most of its tails, so a steady company gets a range several times wider than its own record, and a volatile one gets a range far too narrow. On the 26 cases, the pooled range scored worse than the bare forecast for Walmart and P&G (interval score 0.410 against 0.262 for Walmart revenue).

The issue proposes the standard fix for pooling errors of series on different scales: divide each pooled miss by its own company's typical miss, then multiply by the target company's typical miss. The pool then lends its shape (how often and how far a miss runs past the typical one) while each company keeps its own size.

This item measures that idea on M9's own rolling test, with the scale rule and the verdict fixed here before any result of the scaled range is seen. The test is not fully blind: M9's pooled per-company results are what motivated it. It changes no stored range and no number the app shows. If the scaled range wins by the rule below, making it the headline is a separate item (it changes what students see, so it goes through the front-end team).

## The method, fixed before any result

For a forecast made on date D at horizon h (D is the origin's date; every input is known on D):

1. **Known misses.** The pooled pairs known on D at h, exactly M9's `known(pairs, D, h, "pooled", ticker)`: actual filed on or before D.
2. **A company's scale** at (D, h), per item: the median absolute miss of that company's own known pairs at h (revenue in log points, EBIT in margin points), floored at **0.01 log points** (about 1% of revenue) for revenue and **0.005** (half a margin point) for EBIT. It exists only when the company has at least **12** own known pairs at h (M9's `own` minimum) behind at least **8** distinct quarters (monthly origins put about three pairs on each quarter, so 12 pairs can be only 4 quarters); otherwise the company has no scale at (D, h). The scale and the standardised misses come from the same misses, so each company's median |z| is 1 by construction.
3. **Rescaled misses.** Each known pair whose company has a scale is rescaled to the target, per item: e' = e · (s_target / s_company) (`financial_math.rescale_error(e, s_company, s_target)`; written as one ratio so a pair of the target's own company, or any company with the target's scale, keeps its miss to the bit). Pairs whose company has no scale are left out, and the report counts them.
4. **The target's range.** Needs a scale for the target company and at least **20** rescaled pairs, from all companies including the target's own (M9's `pooled` minimum); otherwise the quarter has no range ("not enough history", never filled from elsewhere). Each draw applies e' through M9's `apply_revenue_error` and `apply_margin_error`. Revenue and EBIT share one index, and the pool keeps M9's order, so when every company has the same scale the scaled range equals M9's pooled range to the bit under the same seed.
5. **Draws.** N = 10,000, one generator per subject, seeded `range_seed(f"{subject_id}:baseline", "scaled")` (M9's seed form; horizons draw in order 1 to 4).

Why this method: dividing each residual by a spread for its own series, then multiplying back, is normalized (locally weighted) conformal prediction (Papadopoulos, Vovk & Gammerman 2011, *JAIR* 40:815; Lei et al. 2018, *JASA* 113:1094, with a MAD-type spread), applied to the empirical prediction interval M9 already uses (Williams & Goodman 1971; Lee & Scholtes 2014, *IJF* 30:217). Hyndman & Koehler (2006, *IJF* 22:679) scale errors in the same spirit, though by the naive forecast's in-sample error. Neither the pooled nor the scaled range has a coverage guarantee: the misses cluster in time and are not exchangeable, so the rolling test is the only judge. The median is robust to the single huge misses (Exxon 2020, J&J after Kenvue). Why the floors: a company with a run of near-zero misses would otherwise get a near-zero range; the report counts how often a floor binds, by company and horizon. At h4 the scale lags: in 2021–22 it still carries the 2020 misses.

## The test and the verdict, fixed before any result

On the newest stored range build (`ranges_2026-11-25_1`, 5,496 misses, actuals as of its `actuals_as_of`), with the pairs filtered to that date as the build does:

- **Rolling test** as M9: origins dated 2021-01-01 or later, baseline only, all horizons. The pooled rows are read from the stored build; the scaled rows are computed in memory. Nothing is stored.
- **Common quarters.** Every comparison below is on the quarters where both ranges exist (the scaled range needs the target's own record, so it lacks early quarters, which are the hardest). The report also gives pooled's figures on all its quarters and counts the quarters the scaled range has none for.
- **Per item:** coverage, M9's cluster bootstrap 90% interval and M9's verdict (`ranges_report.verdict`); coverage per company; median width; mean interval score at α = 0.2 (`backtest.interval_score`, divided by actual revenue), overall and per company; information only: a cluster bootstrap 90% interval on the mean interval-score difference, the companies whose own interval score is lower under scaled, each company's share of rescaled pairs with |z| > 3, and how often a floor binds.
- **The scaled range is better** only if all three hold, each on revenue and on EBIT separately: (a) its verdict is at least as good as pooled's (order: met for every company > met on average > inconclusive > failed; the two kinds of fail and "no data" rank equal last), (b) at least as many companies fall inside 65–95% as under pooled, and on at least one of the two items strictly more, and (c) its mean interval score is lower. Otherwise the report says it is not shown to be better, and nothing changes.

## Plan

**Step 0. This doc and its review.** Exit: explainer, analyst and professor reviewed; objections taken or rejected with a reason below.

**Step 1. The scale and the scaled range** (`domains/evaluation/scaled_ranges.py`; `financial_math.rescale_error`). Tests: `rescale_error` property tests (to the same scale it is the identity, exactly; there and back returns the miss within 1e-12 relative; the sign is kept); the scale is the median absolute miss with its floor and both minimums; a pair filed on D + 1 is never used on D (for the scale or the pool); a company below the minimums gives no scale and its pairs are counted as left out; when every company has the same scale, the scaled range equals M9's pooled range to the bit with a shared seed; the same seed gives the same range. Exit: `pytest -q` and ruff green.

**Step 2. The comparison and its command** (`scaled_ranges.compare`, `render`; `python -m domains.evaluation ranges scaled-test [--build B]`, writing `data/reports/eval/<build>_scaled.md`). Tests on a small fixture build: coverage, the verdict order and the "better" rule on hand-made rows, including a case where scaled wins coverage but loses the interval score (not better). Exit: green, and the command runs on the restored snapshot.

**Step 3. Real run and results.** Run on the dec.08 snapshot; record the tables and the verdict below, with the run time. Exit: results written, whichever way they fall.

## Alternatives considered

- **Store a third pool in `range_results`.** Rejected for now: `reproduce_build` compares every stored row with a recomputation, so a new pool changes what every build means, and the app reads stored rows. Worth doing only if the scaled range wins.
- **Scale by the forecast's own size (percent errors).** Revenue misses are already in log points, so they are scale-free in that sense; the problem is that companies differ in how predictable they are, not in size.
- **Company-only ranges (`own`).** M9 has them; they are noisy early and skewed by changes of basis (#162). Scaling keeps the pool's depth for the shape and takes only the size from the company.
- **Volatility from revenue history rather than from misses.** Adds a second model of "how variable"; the miss record is what the range is about.

## Files to change

- `domains/analysis/financial_math.py` (`rescale_error`), `tests/analysis/test_financial_math_properties.py`
- `domains/evaluation/scaled_ranges.py` (new), `domains/evaluation/__main__.py` (`ranges scaled-test`)
- `tests/evaluation/test_scaled_ranges.py` (new)
- `docs/designs/backlog-125-scaled-ranges.md`, then `docs/versions.md`, `docs/team-sync.md` on merge

## Product impact

None today: no stored row, field, code or text the app reads is added, renamed or removed, and no number on any screen changes. It bears on brief Q3 and Q6 (how sure the forecast is, and how Warren's ranges have done): if the scaled range wins, a later item would make it the range the app shows, and the front-end team decides how to explain it.

## Review notes

dec.08.2026. Explainer, analyst (NO-GO on two blockers) and professor (GO).

- **Taken, analyst blocker 1:** rules (a)–(c) all on the common quarters, since the scaled range lacks the early, hardest quarters; pooled on all its quarters and the scaled range's missing quarters are reported beside them.
- **Taken, analyst blocker 2:** `rescale_error` is e · (s_target / s_company), so equal scales give the miss to the bit; the there-and-back property test has a tolerance.
- **Taken, analyst 3:** the scale also needs 8 distinct quarters.
- **Taken, analyst 6, 8, 9 and professor 2, 4:** per-company interval-score wins, floor counts, the h4 lag, the shared-misses note, distinct quarters, and a bootstrap interval on the score difference, all as information.
- **Taken, analyst 7 and explainer 1, 3, 4, 6, 7:** units of the floors, the rescale formula, what the 20 counts, rule (b) per item, the ranking of fails.
- **Taken, professor 1, 3, 5:** citations corrected (normalized conformal and Lee & Scholtes as precedents, Hyndman & Koehler only in spirit); no coverage guarantee said; the test is not fully blind.
- **Taken in part, analyst 5:** each company's share of |z| > 3 is reported. A row without basis-flagged pairs is left to a follow-up issue, since the basis flags live in the track-record code and need their own design for pairs.
- **Product impact:** none, checked by the explainer; no product-lead review needed for a change that adds nothing the app reads.

Gatekeeper on PR #784: GO, no blockers. Its two notes are taken in the same PR: the report now shows each pool's coverage and cluster bootstrap interval on the common quarters, and the floor counts by horizon.

## Results

dec.08.2026, on the dec.08 snapshot (schema 26), build `ranges_2026-11-25_1` (actuals as of 2026-11-24; `ranges reproduce` OK first: 5,496 misses, 15,664 ranges). `python -m domains.evaluation ranges scaled-test` takes about 4 s. Full report: `data/reports/eval/ranges_2026-11-25_1_scaled.md` (not in git; the tables below are copied from it).

**Verdict: the scaled range is better by the rule fixed in advance.** On the 1,882 common quarters per item:

| Item | Verdict, pooled | Verdict, scaled | Companies in 65–95%, pooled → scaled | Mean interval score, pooled → scaled | Score difference, 90% cluster interval (information) |
|---|---|---|---|---|---|
| Revenue | failed: too wide | met on average | 3 → 5 | 0.607 → 0.595 | −0.073 to +0.048 |
| EBIT | failed: too wide | failed: too wide | 3 → 7 | 0.297 → 0.275 | −0.043 to −0.003 |

Coverage on the common quarters, with M9's cluster bootstrap 90% interval: revenue pooled 84.4% (80.9–87.6%), scaled 83.2% (78.1–88.1%); EBIT pooled 84.8% (81.1–88.2%), scaled 88.2% (84.8–91.4%). Pooled on all its 2,076 rolling quarters covers 82.4% (revenue) and 83.6% (EBIT); on the common quarters it fails as too wide, because the 194 quarters the scaled range lacks (no own record yet, mostly 2021) are the hardest ones.

Coverage by company, pooled → scaled:

| | AAPL | CAT | JNJ | KO | MSFT | PG | WMT | XOM |
|---|---|---|---|---|---|---|---|---|
| Revenue | 84.6 → 59.2% | 75.4 → 98.2% | 89.6 → 75.0% | 96.7 → 99.2% | 100 → 80.0% | 100 → 80.8% | 100 → 78.9% | 29.3 → 93.7% |
| EBIT | 93.4 → 83.8% | 99.6 → 89.0% | 80.0 → 74.2% | 75.8 → 85.4% | 97.5 → 100% | 95.4 → 86.7% | 100 → 93.4% | 38.1 → 93.3% |

What it says, straight:

- **The steady companies get honest ranges.** Walmart's revenue range shrinks from about 39% of revenue wide to about 6%, and still holds 79% of actuals; its interval score falls from 0.40 to 0.08. Microsoft and P&G move the same way.
- **Exxon is finally covered** (29% → 94% on revenue), but by a range about 1.8 times revenue wide, and its interval score gets worse (1.67 → 1.92): the range is honest about Exxon, not useful.
- **It is not a clean win everywhere.** Apple's revenue range is now too narrow (59%), Caterpillar's and Coca-Cola's revenue ranges too wide (98–99%), and the revenue score gain is small enough that its interval includes zero. The EBIT gain is clear (interval below zero).
- **The EBIT floor binds for Walmart every time** (251 of 251 rows, at every horizon): its typical EBIT miss is under half a margin point, so the floor, not its record, sets its EBIT range. The doc's claim that the floors would bind only on a degenerate record was wrong for Walmart. Revenue's floor binds on 22 of Walmart's 251 rows (h2 and h3 only) and never elsewhere.
- **Tails come from basis changes.** 29% of J&J's and 26% of P&G's rescaled pairs sit beyond three typical misses (5–16% for the others), consistent with the Kenvue and P&G recasts (#162) feeding the shape every company borrows. *Corrected dec.08.2026 (#785, `docs/designs/backlog-785-apple-basis.md`): P&G has only 6 pairs flagged as a change of basis (FY2019Q3 and Q4); most of its tail pairs are ordinary EBIT misses, so the recasts explain J&J's, Coca-Cola's and part of Exxon's tails, not P&G's.*
- At h4 the scale still carries 2020's misses in 2021–22.

What follows: nothing changes in the app or in stored ranges in this item. Making the scaled range the one Warren shows is a follow-up issue for the front-end team and the engine (a stored pool, the track record and the run ranges), with the Apple and Exxon cases and the Walmart floor to settle first.
