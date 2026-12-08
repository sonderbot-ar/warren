# Backlog #785 items 1 and 4: why Apple's scaled range is too narrow, and the scaled range without changes of basis

Issue: https://github.com/sonderbot-ar/warren/issues/785 · Branch `backlog-785-apple-basis` · Follows v0.10.113 (backlog #125, `docs/designs/backlog-125-scaled-ranges.md`).

## Problem

v0.10.113 measured a range built from every company's past misses, each resized to the company being forecast (the pool lends the shape, the company keeps its size). It beat M9's pooled range by the rule fixed in advance, but #785 lists what must be settled before it becomes the range Warren shows. This item takes two of them, both information only:

1. **Apple's revenue range is too narrow** under scaling: it held 59.2% of actuals on the common quarters (pooled: 84.6%). #785 asks why before it is shown.
2. **Changes of reporting basis feed every company's tails** (#162: J&J after Kenvue, Coca-Cola 2019, Exxon 2019, a few P&G quarters). In v0.10.113 29% of J&J's and 26% of P&G's rescaled pairs sat beyond three typical misses. The analyst asked (design review of #125, item 5) for an information-only line without them.

Neither changes a stored row or a number the app shows. Items 2 (Exxon), 3 (Walmart's EBIT floor), 5 (a stored pool) and the fallback for early quarters stay open on #785.

What was looked at before this doc was written: a first pass over Apple's common revenue rows (inside, below and above by fiscal quarter, horizon and calendar year, and the realised miss over the scale it had on the forecast date). The method below turns that pass into a report section for every company, so the reading does not rest on Apple alone, and fixes the line without changes of basis before any of its results is seen.

## The method

### A. Where a company's scaled range misses (item 1)

On the common rolling quarters of v0.10.113's test (build `ranges_2026-11-25_1`, origins from 2021-01-01, baseline, all horizons), for each company and item:

- **Below and above:** how many actuals fell under p10 and over p90.
- **By year:** coverage by calendar year of the quarter's end.
- **Realised miss in typical misses:** for each row, the quarter's own miss (revenue `log_ratio(actual, forecast)`, EBIT `margin_error(actual, forecast, actual revenue)`, the definitions M9 stores) divided by the target's scale on the forecast date, z = e / s. The report gives median |z| and mean z. Median |z| near 1 says the scale on the forecast date matched the misses that followed; well above 1, the misses outgrew the scale (it lags a change); mean z far from 0 says the misses ran one way. Every input is the row's own forecast, actual and scale, all already in the test; nothing new is read.

How the reading is said: a company's too-narrow range is put down to a lagging scale when its median |z| is above 1.5 and to one-sided misses when |mean z| is above 0.5 with more than two thirds of its misses on one side; the years that carry the misses are named from the year table. These cut-offs describe; they decide nothing.

### B. The scaled range without changes of basis (item 4)

- **Which pairs.** A known pair (origin, horizon) is a change of basis when its revenue or its EBIT quarter is flagged by `run_ranges.basis_flags` (the `hindsight` `restated_basis` rule since v0.9.7: the filing that reported the actual gave last year's quarter a figure more than 0.5% from the run's). Both items leave together, so revenue and EBIT still share one draw index.
- **Point in time.** Flags are read once per company with the filings public by the build's `actuals_as_of`. A pair's flag depends only on the run of its origin and the filing that first reported its actual, which is public on the pair's `filed_at`, so a pair known on D carries the same flag read on D as on `actuals_as_of`. Step 2 checks this on the real data: for every company, flags read at each year end from 2019 to 2025 equal the final flags restricted to pairs filed by then.
- **The line.** The scaled range is rebuilt with those pairs left out of both the scale and the pool (same floors, minimums and seed form, pool name `scaled_no_basis`), and compared with the scaled range on the quarters where both exist and the actual is reported: coverage, M9's verdict, companies inside 65–95%, mean interval score, coverage per company, and each company's share of rescaled pairs beyond three typical misses. The actuals of the rows being scored are not touched: a quarter that is itself a change of basis is still scored (v0.9.37 counts those apart in the evaluation reports).
- **What it decides:** nothing. It says whether the scaled range's tails, and Apple's or anyone's coverage, lean on the changes of basis. Whether a shown range should leave them out is part of #785 item 5.

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor; objections taken or rejected with a reason below. Exit: review recorded.

**Step 1. The miss table** (`scaled_ranges.miss_profile`, a new section of `render`). Tests on hand-made rows: below and above counts, coverage by calendar year, z for revenue and EBIT from the row's own forecast, actual and scale, median |z| and mean z, the reading's cut-offs (a lagging scale, one-sided misses, neither), rows without a scale or an actual skipped. Exit: `pytest -q` and ruff green.

**Step 2. The line without changes of basis** (`scaled_ranges.scaled_rolling_rows(..., drop=flags)`, `basis_pairs`, a new section of `render`). Tests: a flagged pair leaves the scale and the pool, by either item; with no flags the rows equal the scaled rows to the bit; a company left with too few pairs has no scale; the section's figures on a small fixture. Real-data check: the flags are point in time (above). Exit: green, and the command runs on the restored snapshot.

**Step 3. Real run and results.** `python -m domains.evaluation ranges scaled-test` on the dec.08 snapshot; record the tables and the reading below, with the run time. Exit: results written, whichever way they fall.

## Alternatives considered

- **A seasonal or a per-fiscal-quarter scale for Apple.** Not until the table says Apple's misses sit in one fiscal quarter; the first pass found them spread evenly over Q1 to Q4.
- **A faster scale (a shorter window or an exponentially weighted median).** It answers a lagging scale, but it is a new rule that changes the range; it belongs with item 5 once this table says where the lag bites, and must be fixed before its own test.
- **Dropping flagged pairs only from the pool, not the scale.** Rejected: the scale and the pool are the same misses by design (#125, method step 2), so each company's median |z| stays 1.

## Files to change

- `domains/evaluation/scaled_ranges.py`, `tests/evaluation/test_scaled_ranges.py`
- `docs/designs/backlog-785-apple-basis.md`, then `docs/versions.md`, `docs/team-sync.md` on merge

## Product impact

None: no stored row, field, code or text the app reads is added, renamed or removed, and no number on any screen changes. It bears on brief Q3 and Q6 (how sure the forecast is, and how Warren's ranges have done) through #785: what it finds about Apple and about changes of basis is what the front-end team needs to know before a scaled range is shown and explained.
