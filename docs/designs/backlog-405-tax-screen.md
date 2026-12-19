# Backlog #405: where the tax rate's year screen fires, and where it comes close

Issue: https://github.com/sonderbot-ar/warren/issues/405 (from the #400 design review) · Branch `backlog-405-tax-borderline`.

## Problem

Since v0.9.76 (#400) a profitable year whose own tax rate (its tax / its pretax) is outside `TAX_RATE_BOUNDS` (0% to 50%) is left out of the run's three-year tax rate. The #400 review named three gaps the fixed screen does not close:

1. **One-offs inside the bounds pass through.** PG FY2019 at 34.7% (a mostly non-deductible goodwill impairment) and WMT FY2019 at 37.4% stay in silently.
2. **The cut-off is sharp.** MSFT FY2018 at 54.6% is left out; a year at 49% would stay in with no note.
3. **A filer whose normal rate sits near a bound could flip in and out** on the bound, not on its profits.

The issue asks, before any rule change: list the years within 5 points of either bound, consider a screen relative to the company's own median (no new constant without a source), and test the flip case on real data.

## Decision

**Measure first, change nothing yet.** This track builds a read-only report that answers the three questions on every fiscal year Warren can read, as known on any date, and records the results here. Whether a rule changes is decided from the results (Step 2), not before. A rule change would be a new reading-rules version in a separate track; no Structure Guide decision is touched either way.

## Plan

- **Step 0.** This design doc. No build plan change (a backlog item).

- **Step 1. The report** (`domains/analysis/tax_screen.py`, command `python -m domains.analysis tax-screen [--ticker T] [--as-of D]`).
  - Reads each company's annual figures through the engine's own `load_history(conn, cik, as_of)` and `resolve` (the same chains a run's `history:pretax`, `history:tax` and `history:revenue` rows use), so the years and figures are exactly those a run on `as_of` would read: point-in-time, nothing after `as_of`. A year with revenue but no readable pretax or tax is listed as unreadable.
  - Sorts each year: `loss` (pretax ≤ 0, #393), `outside` (own rate outside the bounds, #400), `near_bound` (inside, within `NEAR_BOUND` = 5 points of a bound, both ends included: 0%–5% or 45%–50%) or `inside`. `NEAR_BOUND` is the issue's own margin and chooses which years are *listed*, never which a run reads.
  - For each year, its distance from the median own rate of the company's *other* profitable inside years (so a one-off does not pull its own yardstick). Shown, never judged: a relative screen needs a threshold with a source (gap 1).
  - For each window of three consecutive readable years above the statutory floor (`uses_statutory_tax`) that keeps a near-bound year: the rate a run reads today (`tax_years`' kept years, before the clip) and the rate without the near-bound years (gap 2: what the sharp cut-off is worth).
  - `flip_risk` when a company's own median rate is itself within `NEAR_BOUND` of a bound (gap 3).
  - Two closing lists over all companies: the inside years furthest from their company's other years' median (gap 1's candidates), and the inside years closest to a bound (gap 2, even when none is within 5 points).
  - Tests (`tests/analysis/test_tax_screen.py`): each kind at and around every edge (0%, 5%, 45%, 50%, a zero pretax); a Hypothesis property that `outside` is exactly what `math_engine.tax_years` leaves out and a near-bound year is always kept; windows (listed, not listed, nothing left without the near years, a gap in the years, a statutory window); the median leaves the year itself out; flip risk; the printed lines; on Test Corp, the report reads the same pretax, tax and revenue the run reads, a near-bound year edited into the filings is listed while the run still keeps it, a year filed after the date is not read; the command.
  - Exit: tests, ruff, ruff format and mypy clean; no engine module other than the CLI changes; no stored row, run or number changes.

- **Step 2. Real data.** Run the report on the restored snapshot as of 2026-12-10 and five earlier dates (2012-06-30, 2016-06-30, 2019-06-30, 2021-06-30, 2024-06-30), record the results below and decide, per gap, whether a rule change is worth a track. Exit: results recorded, #405 closed or narrowed, any follow-up filed.

## Alternatives considered

- **Change the rule now (a relative screen, or tighter bounds).** The issue itself says measure first, and #400's alternatives already rejected tighter fixed bounds for lack of a source. Step 2's numbers decide.
- **Scan stored runs' history rows instead of the filings.** Stored runs only cover windows from FY2016 on and mix vintages; the filings as of a date cover FY2007 on and are what any future run reads. The stored runs were cross-checked by hand (same outside years, no near-bound year).
- **Flag years on the distance from the median.** That needs a threshold; the report shows the distance and leaves the threshold to a decision backed by a source.

## Files to change

`domains/analysis/tax_screen.py` (new), `domains/analysis/__main__.py` (the command), `tests/analysis/test_tax_screen.py` (new), and `docs/versions.md`, `docs/team-sync.md` on merge.

## Product impact

None. The report is for the engine team's measurements, not for the app: no call, field, code, text or number the app reads changes, and no brief question (`docs/product/brief.md`) is served, changed or broken. The finding that matters to students is already in the #400 lesson ("a screen, not a cure"); Step 2's results say whether that sentence needs an example.

## Results (Step 2, dec.19.2026)

On the restored snapshot `warren-20261210T104556Z` (8 companies, 151 readable fiscal years FY2007–FY2026 as of 2026-12-10; no year unreadable):

- **Gap 2, the sharp cut-off: no year is within 5 points of a bound, at any of the six dates.** The inside years closest to a bound are Exxon FY2009 43.5% (6.5 points from 50%), J&J FY2021 7.2% (7.2 from 0%), Exxon FY2011 42.4%, FY2013 42.0% and FY2010 40.7%. So no window today holds a year the cut-off treats differently from a neighbour a few points away; the sharp edge is real in principle but has no case in the Phase 1 universe.
- **Gap 3, the flip case: no company is at risk.** Own medians run from 17.1% (J&J) to 32.2% (Walmart) as of 2026-12-10, and 20.6% to 40.1% (Exxon, then still in its high-rate upstream years) as of 2019-06-30; none is within 5 points of a bound.
- **Outside years are exactly #400's, plus one it could not see.** CAT FY2016 138.1% and FY2017 81.8%, J&J FY2017 92.6%, KO FY2017 81.4% (82.5% in the vintage known in 2019), MSFT FY2018 54.6%, Exxon FY2016 −5.1% and FY2017 −6.3%, as #400's analyst found on stored runs; and **Caterpillar FY2009 at −47.5%**, a profitable year with a tax benefit (the recession year), outside any stored run's window. A run whose window holds FY2009 would leave it out, as the rule intends. Exxon FY2020 is a loss year (#393).
- **Gap 1, one-offs inside the bounds.** The inside years furthest from their company's other years' median are MSFT FY2015 34.1% (+15.1 points), Exxon FY2009 to FY2013 (40% to 44%, +10 to +14), PG FY2019 34.7% (+12.3), Apple FY2020 and FY2021 (14.4%, 13.3%; −10 to −11) and J&J FY2021 7.2% (−10.6). Most of these are not one-offs: Exxon's 2009–2013 rates are its normal rate in years of high upstream taxes, and Apple's 2020–2021 rates are its normal rate after the 2017 reform. A screen relative to the company's median would flag those ordinary regime years as readily as PG FY2019's impairment, so on these filings it would mislabel more years than it would correct, and it would still need a threshold with a source. Only MSFT FY2015 (the year of its phone-business write-off, to be checked by the analyst) and PG FY2019 look like true one-offs, at 12 to 15 points from the median.

**Decision from the results.** No rule change. The fixed 0%–50% screen leaves out every year more than 16 points from its company's other years' median (the furthest inside year is 15.1 points away) and has no near-bound or flip case; a relative screen would trade two true one-offs for several ordinary regime years. The two inside one-offs stay a known limit, already said in the #400 lesson. #405 is closed with this report; the report stays as a command to run again when the universe grows (a new company with a normal rate near 0% or 50% would show `FLIP RISK` or near-bound years at once).
