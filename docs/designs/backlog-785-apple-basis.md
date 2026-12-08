# Backlog #785 items 1 and 4: why Apple's scaled range is too narrow, and the scaled range without changes of basis

Issue: https://github.com/sonderbot-ar/warren/issues/785 · Branch `backlog-785-apple-basis` · Follows v0.10.113 (backlog #125, `docs/designs/backlog-125-scaled-ranges.md`).

## Problem

v0.10.113 measured a range built from every company's past misses, each resized to the company being forecast (the pool lends the shape, the company keeps its size). It beat M9's pooled range by the rule fixed in advance, but #785 lists what must be settled before it becomes the range Warren shows. This item takes two of them, both information only:

1. **Apple's revenue range is too narrow** under scaling: it held 59.2% of actuals on the common quarters (pooled: 84.6%). #785 asks why before it is shown.
2. **Changes of reporting basis feed every company's tails** (#162: J&J after Kenvue, Coca-Cola 2019, Exxon 2019, a few P&G quarters). In v0.10.113 29% of J&J's and 26% of P&G's rescaled pairs sat beyond three typical misses (P&G's are mostly not changes of basis: see the correction below). The analyst asked (design review of #125, item 5) for an information-only line without them.

Neither changes a stored row or a number the app shows. Items 2 (Exxon), 3 (Walmart's EBIT floor), 5 (a stored pool) and the fallback for early quarters stay open on #785.

What was looked at before this doc was written: a first pass over Apple's common revenue rows (inside, below and above by fiscal quarter, horizon and calendar year, and the realised miss over the scale it had on the forecast date). The method below turns that pass into a report section for every company, so the reading does not rest on Apple alone, and fixes the line without changes of basis before any of its results is seen.

## The method

### A. Where a company's scaled range misses (item 1)

On the common rolling quarters of v0.10.113's test (build `ranges_2026-11-25_1`, origins from 2021-01-01, baseline, all horizons), for each company and item.

**The standardised miss.** For each row, z = e / s: the quarter's own miss e (revenue `log_ratio(actual, forecast)`, EBIT `margin_error(actual, forecast, actual revenue)`, the definitions M9 stores) divided by the target's scale s on the forecast date, after its floor (`Scale.value`, the number the range used). This is the standardised (scaled) residual of the forecasting literature (Diebold, Gunther & Tay 1998, *IER* 39:863). In the scale's own window each company's median |z| is 1 by construction (#125, method step 2); on the quarters that follow it need not be. Every input is the row's own forecast, actual and scale, already in the test; nothing new is read.

**Bias and spread apart** (professor, item 1). Median |z| mixes the two: if every miss sat at z = +2 the scale did not lag, the forecast was biased. So the report gives **bias**, the median z, and **spread**, the median |z − median z|, separately (Christoffersen 1998, *IER* 39:841, tests coverage and clustering as separate failures). Spread well above 1 says the misses outgrew the scale on the forecast date (the scale lags a change in how predictable the company is; Gibbs & Candès 2021, NeurIPS 34, on calibration windows that fall behind a shift); bias far from 0 says the forecast ran one way.

**By calendar year** (analyst, B1). Misses run in streaks of one sign (Apple: FY2021 all above, FY2023 to FY2024Q3 all below), which net out over the whole window, so the table is by calendar year of the quarter's end, for every company and item: rows, distinct quarters, coverage, below p10, above p90, bias, spread, and the share of distinct quarters whose mean z is positive (analyst, B2; professor, item 3: about twelve rows land on each quarter, three origins times four horizons, so shares are counted over quarters, not rows).

**By horizon and by fiscal quarter** (analyst, S4; professor, item 2), for a company and item whose scaled coverage on the common quarters is below 65%: the same columns. A lag should grow with the horizon; bias need not. Apple's FY2023 had 53 weeks, so one 14-week quarter sits in the window.

**How the reading is said.** A year is *one-sided* when at least 3 of its quarters are scored and at least three quarters of them have mean z of one sign with |bias| above 1; the scale is *too small* that year when spread is above 1.5. These cut-offs describe; they decide nothing. The reading for a too-narrow company names the years that are one-sided or too small and how many of its rows outside the range they hold.

### B. The scaled range without changes of basis (item 4)

- **Which pairs.** A known pair (origin, horizon) is a change of basis when its revenue or its EBIT quarter is flagged by `run_ranges.basis_flags`: the `restated_basis` code of `domains/evaluation/hindsight.py` (v0.9.7), set when the filing that first reported the actual gives the same quarter of the year before a figure more than 0.5% away from the one the origin's run used, so the miss mixes a change of reporting with a forecast error. The name "hindsight" is the module's (forecast against what was reported afterwards); the flag is not look-ahead (below). The flag also marks Warren's own derived fourth quarters that disagree (`harness.basis_change`, `domains/evaluation/harness.py`), and Exxon's flagged quarters (FY2019Q3 to FY2020Q2) overlap real 2020 misses, so the report lists each company's flagged periods beside the line (analyst, S2). Both items leave together, so revenue and EBIT still share one draw index.
- **Point in time.** Flags are read once per company with the filings public by the build's `actuals_as_of`. A pair's flag depends only on its origin's run and the filing that first reported its actual, public on the pair's `filed_at`. The analyst checked it on the real data in review: for J&J, Coca-Cola, Exxon and P&G, flags read at each year end from 2019 to 2025 (recomputed from the filings public then) equal the final flags restricted to pairs filed by then, with no difference. Step 2 repeats the check for all eight companies; any difference fails the step.
- **The line.** The scaled range is rebuilt with those pairs left out of both the scale and the pool, with #125's floors and minimums (12 own pairs on 8 quarters for a scale, 20 rescaled pairs for a range) and its seed form under the pool name `scaled_no_basis`. It is compared with the scaled range on the quarters where both exist and the actual is reported (a set that can be smaller than #125's common set; every figure of both is computed on it): coverage, M9's verdict, companies inside 65–95%, mean interval score, coverage per company, and each company's share of rescaled pairs beyond three typical misses, for both.
- **Scored quarters that are themselves changes of basis** stay scored (v0.9.37 counts those apart in the evaluation reports), but they are not forecast misses, and a tighter range will miss them mechanically (analyst, B3). So coverage per company is given twice: on all common quarters, and on the quarters whose own pair is not flagged (professor, item 5).
- **What it decides:** nothing. It says whether the scaled range's tails, and any company's coverage, lean on the changes of basis. Whether a shown range should leave them out is part of #785 item 5.

**A correction to #125 and to #785 item 4.** Both put P&G's tails down to recasts. On the data they are not: P&G has 6 flagged pairs (FY2019Q3 and Q4); the other 84 of its pairs beyond three typical misses are unflagged EBIT misses from FY2019 to FY2024 (analyst, item 4, on a full-sample scale). J&J (41 flagged, 70 not), Coca-Cola (29, 51) and Exxon (9, 34) have both kinds; Apple has no flags at all, so this line reaches Apple only through the pool's shape. #125's Results get a dated correction note.

## Design review

dec.08.2026, on the first draft. Explainer: 14 gaps, taken (z uses the floored scale; the minimums and the common set are stated; the output path is #125's `data/reports/eval/<build>_scaled.md`; `run_ranges` is listed among the files read; the year-end check recomputes the flags). Professor: NO-GO on one point, taken: bias and spread are read apart; suggestions taken (horizon table, quarter counts, sources, the standardised residual named, the `hindsight` name explained, coverage with and without flagged scored quarters); the student explainer idea is left to the front-end team (#785 item 5). Analyst: NO-GO on three points, all taken (by year, over distinct quarters, coverage with and without flagged scored rows); suggestions S1, S2 and S4 taken; S3 (judge a row against the pool's own z quantiles at that date) not taken: the range already is those quantiles times the scale, so "outside the range" is that test, and bias and spread split the cause more plainly.

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor; objections taken or rejected with a reason below. Exit: review recorded.

**Step 1. The miss table** (`scaled_ranges.miss_profile`, a new section of `render`). Tests on hand-made rows: z for revenue and EBIT from the row's own forecast, actual and floored scale; bias and spread (a constant z = +2 gives bias 2 and spread 0); the year, horizon and fiscal-quarter tables with rows, distinct quarters, below and above; the one-sided share over quarters, not rows; the reading's cut-offs (one-sided, too small, both, neither, fewer than 3 quarters); rows without a scale or an actual skipped. Exit: `pytest -q` and ruff green.

**Step 2. The line without changes of basis** (`scaled_ranges.scaled_rolling_rows(..., drop=flags)`, `basis_pairs`, a new section of `render`). Tests: a flagged pair leaves the scale and the pool, by either item; with no flags the rows equal the scaled rows to the bit; a company left with too few pairs has no scale; coverage with and without flagged scored rows, and the flagged periods listed, on a small fixture. Real-data check: the flags are point in time for all eight companies (above). Exit: green, and the command runs on the restored snapshot.

**Step 3. Real run and results.** `python -m domains.evaluation ranges scaled-test` on the dec.08 snapshot (report `data/reports/eval/<build>_scaled.md`); record the tables and the reading below, with the run time. Exit: results written, whichever way they fall.

## Alternatives considered

- **A seasonal or a per-fiscal-quarter scale for Apple.** Not until the table says Apple's misses sit in one fiscal quarter; the first pass found Apple's revenue rows inside the range evenly over Q1 to Q4 (33 of 54, 35 of 60, 32 of 60, 35 of 54); Step 1's fiscal-quarter table reports it.
- **A faster scale (a shorter window or an exponentially weighted median).** It answers a lagging scale, but it is a new rule that changes the range; it belongs with item 5 once this table says where the lag bites, and must be fixed before its own test.
- **Dropping flagged pairs only from the pool, not the scale.** Rejected: the scale and the pool are the same misses by design (#125, method step 2), so each company's median |z| stays 1.

## Files to change

- `domains/evaluation/scaled_ranges.py`, `tests/evaluation/test_scaled_ranges.py` (reads `run_ranges.basis_flags`, unchanged)
- `docs/designs/backlog-125-scaled-ranges.md` (a dated correction under Results)
- `docs/designs/backlog-785-apple-basis.md`, then `docs/versions.md`, `docs/team-sync.md` on merge

## Product impact

None: no stored row, field, code or text the app reads is added, renamed or removed, and no number on any screen changes. It bears on brief Q3 and Q6 (how sure the forecast is, and how Warren's ranges have done) through #785: what it finds about Apple and about changes of basis is what the front-end team needs to know before a scaled range is shown and explained.
