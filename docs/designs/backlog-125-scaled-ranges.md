# Backlog #125: ranges from pooled misses scaled to each company

Issue: https://github.com/sonderbot-ar/warren/issues/125 · Branch `backlog-125-scaled-ranges` · Status: in progress (dec.08.2026)

## Problem

M9's headline range (`pooled`, `domains/evaluation/ranges.py`) applies every company's past misses, as they are, to the forecast of any company. It meets 80% coverage only on average. In M9's build, revenue coverage was 100% for Microsoft, P&G and Walmart and 23.4% for Exxon (`docs/designs/m9-honest-ranges.md`, Results). Exxon's misses are a small share of the pool but most of its tails, so a steady company gets a range several times wider than its own record, and a volatile one gets a range far too narrow. On the 26 cases, the pooled range scored worse than the bare forecast for Walmart and P&G (interval score 0.410 against 0.262 for Walmart revenue).

The issue proposes the standard fix for pooling errors of series on different scales: divide each pooled miss by its own company's typical miss, then multiply by the target company's typical miss. The pool then lends its shape (how often and how far a miss runs past the typical one) while each company keeps its own size.

This item measures that idea on M9's own rolling test, with the scale rule and the verdict fixed here before any result is seen. It changes no stored range and no number the app shows. If the scaled range wins by the rule below, making it the headline is a separate item (it changes what students see, so it goes through the front-end team).

## The method, fixed before any result

For a forecast made on date D at horizon h (D is the origin's date; every input is known on D):

1. **Known misses.** The pooled pairs known on D at h, exactly M9's `known(pairs, D, h, "pooled", ticker)`: actual filed on or before D.
2. **A company's scale** at (D, h), per item: the median absolute miss of that company's own known pairs at h (revenue in log points, EBIT in margin points), floored at **1% of revenue** (0.01) for revenue and **0.5 margin points** (0.005) for EBIT. It exists only when the company has at least **12** own known pairs at h (M9's `own` minimum); otherwise the company has no scale at (D, h).
3. **Standardised misses.** Each known pair whose company has a scale becomes z = e / s_company, per item. Pairs whose company has no scale are left out and counted.
4. **The target's range.** Needs a scale for the target company and at least **20** standardised pairs (M9's `pooled` minimum); otherwise the quarter has no range ("not enough history", never filled from elsewhere). Each draw applies e' = z · s_target, per item, through `financial_math` (`rescale_error`, then M9's `apply_revenue_error` and `apply_margin_error`). Revenue and EBIT share one index, as in M9.
5. **Draws.** N = 10,000, one generator per subject, seeded `range_seed(f"{subject_id}:baseline", "scaled")` (M9's seed form; horizons draw in order 1 to 4).

Why the median absolute miss: it is robust to the single huge misses (Exxon 2020, J&J after Kenvue) that drive the problem, and it is the usual scale for scaled errors (Hyndman & Koehler 2006, *IJF* 22:679, use a mean absolute scale; a median keeps one outlier from setting it). Why the floors: a company with a run of near-zero misses would otherwise get a near-zero range; 1% of revenue and half a margin point are below every company's M9 median miss, so they bind only on a degenerate record.

## The test and the verdict, fixed before any result

On the newest stored range build (`ranges_2026-11-25_1`, 5,496 misses, actuals as of its `actuals_as_of`), with the pairs filtered to that date as the build does:

- **Rolling test** as M9: origins dated 2021-01-01 or later, baseline only, all horizons. The pooled rows are read from the stored build; the scaled rows are computed in memory. Nothing is stored.
- **Per item:** coverage, M9's cluster bootstrap 90% interval and M9's verdict (`ranges_report.verdict`: met on average, met for every company, inconclusive, failed); coverage per company; median width; mean interval score at α = 0.2 (`backtest.interval_score`, divided by actual revenue) on the quarters where both ranges exist, overall and per company.
- **The scaled range is better** only if, on **both** items: (a) its verdict is at least as good as pooled's (order: met for every company > met on average > inconclusive > failed), (b) at least as many companies fall inside 65–95% as under pooled, with more on at least one item, and (c) its mean interval score on the common quarters is lower. Otherwise the report says it is not shown to be better, and nothing changes.

## Plan

**Step 0. This doc and its review.** Exit: explainer, analyst and professor reviewed; objections taken or rejected with a reason below.

**Step 1. The scale and the scaled range** (`domains/evaluation/scaled_ranges.py`; `financial_math.rescale_error`). Tests: `rescale_error` property tests (rescaling to the same scale is the identity; scaling by s then by 1/s returns the miss; the sign is kept); the scale is the median absolute miss with its floor and its minimum; a pair filed on D + 1 is never used on D (for the scale or the pool); a company below 12 own pairs gives no scale and its pairs are counted as left out; when every company has the same scale, the scaled range equals M9's pooled range digit for digit (same seed form aside, checked with a shared seed); the same seed gives the same range. Exit: `pytest -q` and ruff green.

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

(to be filled in Step 0)

## Results

(to be filled in Step 3)
