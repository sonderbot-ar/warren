# Backlog #405: where the tax rate's year screen fires, and where it comes close

Issue: https://github.com/sonderbot-ar/warren/issues/405 (from the #400 design review) · Branch `backlog-405-tax-borderline` · PR #938, gatekeeper GO dec.19.2026 (no blocking items). Follow-up: #939.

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
  - For each year, its distance from the median own rate of the company's *other* profitable inside years (so a one-off does not pull its own yardstick), and from the median of its *earlier* profitable inside years only (what a screen could have known when the year was filed; the other years' median looks ahead, analyst). Shown, never judged: a relative screen needs a threshold with a source (gap 1).
  - For each window of three consecutive readable years above the statutory floor (`uses_statutory_tax`) that keeps a near-bound year: the rate a run reads today (`tax_years`' kept years, before the clip) and the rate without the near-bound years (gap 2: what the sharp cut-off is worth).
  - `flip_risk` when a company's own median rate is itself within `NEAR_BOUND` of a bound (gap 3).
  - Three closing lists over all companies: the 10 inside years furthest from their company's other years' median, the 10 furthest from its earlier years' median (gap 1's candidates), and the 5 inside years closest to a bound (gap 2, even when none is within 5 points); ties by ticker then year.
  - Without `--as-of` the command reads the last ended New York day, as `debt-checks` and `misdated-scan` do. A year a window holds is one with revenue; a year with no readable pretax or tax is listed as unreadable. The "rate without the near-bound years" is over the window's other kept years (loss and outside years stay out, as in the run), before the clip to 0%–50%; "-" when nothing else is kept.
  - Tests (`tests/analysis/test_tax_screen.py`): each kind at and around every edge (0%, 5%, 45%, 50%, a zero pretax); a Hypothesis property that `outside` is exactly what `math_engine.tax_years` leaves out and a near-bound year is always kept; windows (listed, not listed, nothing left without the near years, a gap in the years, a statutory window); the median leaves the year itself out, and the earlier years' median reads only earlier years; flip risk; the printed lines; on Test Corp, the report reads the same pretax, tax and revenue the run reads, a near-bound year edited into the filings is listed while the run still keeps it, a year filed after the date is not read; the command.
  - Exit: tests, ruff, ruff format and mypy clean; no engine module other than the CLI changes; no stored row, run or number changes.

- **Step 2. Real data.** Run the report on the restored snapshot as of 2026-12-10 and five earlier dates (2012-06-30, 2016-06-30, 2019-06-30, 2021-06-30, 2024-06-30), record the results below and decide, per gap, whether a rule change is worth a track. Exit: results recorded, #405 closed or narrowed, any follow-up filed.

## Alternatives considered

- **Change the rule now (a relative screen, or tighter bounds).** The issue itself says measure first, and #400's alternatives already rejected tighter fixed bounds for lack of a source. Step 2's numbers decide.
- **Scan stored runs' history rows instead of the filings.** Stored runs only cover windows from FY2016 on and mix vintages; the filings as of a date cover FY2007 on and are what any future run reads. The stored runs were cross-checked by hand (same outside years, no near-bound year).
- **Flag years on the distance from the median.** That needs a threshold; the report shows the distance and leaves the threshold to a decision backed by a source.

## Files to change

`domains/analysis/tax_screen.py` (new), `domains/analysis/__main__.py` (the command), `tests/analysis/test_tax_screen.py` (new), `tests/shared_kernel/test_cli_options.py` (the new `--ticker` as free text, one more dated option), and `docs/versions.md`, `docs/team-sync.md` on merge.

## Product impact

None. The report is for the engine team's measurements, not for the app: no call, field, code, text or number the app reads changes, and no brief question (`docs/product/brief.md`) is served, changed or broken. The finding that matters to students is already in the #400 lesson ("a screen, not a cure"); Step 2's results say whether that sentence needs an example.

## Results (Step 2, dec.19.2026)

On the restored snapshot `warren-20261210T104556Z` (8 companies, 151 readable fiscal years as of 2026-12-10, from FY2007 for most and FY2009 for Exxon, to FY2026; no year unreadable):

- **Gap 2, the sharp cut-off: no year is within 5 points of a bound, at any of the six dates.** The inside years closest to a bound are Exxon FY2009 43.5% (6.5 points from 50%), J&J FY2021 7.2% (7.2 from 0%), Exxon FY2011 42.4%, FY2013 42.0% and FY2010 40.7%. So no window today holds a year the cut-off treats differently from a neighbour a few points away; the sharp edge is real in principle but has no case in the Phase 1 universe.
- **Gap 3, the flip case: no company is at risk.** Own medians run from 17.1% (J&J) to 32.2% (Walmart) as of 2026-12-10, and 20.6% to 40.1% (Exxon, then still in its high-rate upstream years) as of 2019-06-30; none is within 5 points of a bound.
- **Outside years are exactly #400's, plus one it could not see.** CAT FY2016 138.1% and FY2017 81.8%, J&J FY2017 92.6%, KO FY2017 81.4% (82.5% in the vintage known in 2019), MSFT FY2018 54.6%, Exxon FY2016 −5.1% and FY2017 −6.3%, as #400's analyst found on stored runs; and **Caterpillar FY2009 at −47.5%**, a profitable year with a tax benefit (the recession year), outside any stored run's window. A run whose window holds FY2009 would leave it out, as the rule intends. Exxon FY2020 is a loss year (#393).
- **Gap 1, one-offs inside the bounds: real, and no median finds them cleanly.** Against the company's other years, the furthest inside years are MSFT FY2015 34.1% (+15.1 points; its 10-K puts the rate on non-deductible phone-hardware impairment and restructuring, analyst, from memory of the filing), Exxon FY2009–FY2013 (39% to 44%, +10 to +14), PG FY2019 34.7% (+12.3, a mostly non-deductible goodwill impairment, #400 review), Apple FY2020–FY2021 and J&J FY2021 (−10 to −11). But that median looks ahead: Exxon's 2009–2013 rates only look high against its later, lower-rate years; as of 2013-06-30 Exxon's own median was 41.5% (analyst). Against each company's *earlier* years only, the furthest years are almost all a falling rate after a change of regime: Exxon FY2015, FY2019, FY2021, FY2022 (−11 to −17), Apple FY2020–FY2021 and MSFT FY2019 after the 2017 reform, J&J FY2013 and FY2021; only MSFT FY2015 (+10.4) is a one-off in both lists. And a one-off can hide from both: **Apple FY2024** at 24.1% carries a one-time $10.2B charge for the EU State Aid decision (analyst, Apple's FY2024 10-K), yet it sits −0.3 points from Apple's other years' median and −0.5 from its earlier years', because the pre-reform 25%–32% years pull both. It is in today's window: a run as of 2026-12-10 reads FY2024–FY2026 at 18.7%; without FY2024 it would read 16.4%. MSFT FY2019 at 10.2% (a $2.6B benefit from moving intangible property, analyst, from memory) may be a one-off the other way.

**Decision from the results.** No rule change. On these filings the fixed 0%–50% screen has no near-bound year and no flip case. A screen relative to a company's median would need a threshold no source gives (professor: Koller, Goedhart and Wessels normalise item by item from the tax footnote; Damodaran moves the effective rate toward the marginal rate, neither uses a statistical band), and on these eight companies it would flag regime changes (the 2017 reform, Exxon's falling upstream rates) as readily as one-offs, while still missing Apple FY2024. The fix the literature gives for gap 1 is item by item: take the tax on the one-off out of the year. Company facts do not tag those items reliably (#400), so that is a later track, filed as backlog #939 with Apple FY2024, PG FY2019, MSFT FY2015 and MSFT FY2019 as its cases. #405 is closed with this report; the report stays as a command to run again when the universe grows (a company with a normal rate near 0% or 50% would show `FLIP RISK` or near-bound years at once).

## Design review (dec.19.2026)

- **Explainer.** Thirteen gaps. Taken: the `--as-of` default, what the rate without near-bound years includes, the list sizes and tie order, the unreadable rule (Plan, Step 1); the "16 points" sentence removed; "to be checked" resolved by the analyst. Not taken: the all-outside fallback and the statutory floor are #400's and #385's rules, cited by name; a rule change "worth a track" is now argued per gap in the Decision.
- **Professor, GO, no blockers.** Taken: the literature on why no relative screen (Decision), and "on these filings" for every data claim. Ideas: a lesson pairing PG FY2019 with Exxon FY2011 (both about 12 points from the median, one a one-off, one a regime), and a median within each tax regime; filed with the item-by-item issue.
- **Analyst, NO-GO on the first Results, two blocking items, both taken.** (1) Apple FY2024's EU State Aid charge is a one-off inside the bounds in today's window that neither median finds; now in the Results and the follow-up's cases. (2) The other years' median looks ahead; the report now also shows the earlier years' median, and the Results no longer argue from Exxon's look-ahead gap. Non-blocking, taken: MSFT FY2019, and Exxon's readable years start at FY2009. The code's point-in-time read was confirmed (KO FY2017 82.5% as known in 2019 against 81.4% today).
