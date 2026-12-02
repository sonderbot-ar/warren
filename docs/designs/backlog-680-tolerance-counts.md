# Backlog #680 items 2, 4 and 5: the rounding allowed beside "adds up", counts of rows not read, a fixed clock in a test

Issue: https://github.com/sonderbot-ar/warren/issues/680 (items 2, 4 and 5 of the #679 follow-ups; item 1 merged as v0.10.78) · Branch `backlog-680-tolerance-counts` · Version v0.10.79 when merged.

Status: Done (dec.02.2026). Merged as v0.10.79 (PR #689, merge `cca4ac7`); gatekeeper NO-GO on the Results signs, fixed, then GO; CI green.

## Problem

v0.10.76 (#472) splits revenue by segment, product and region (`domains/fundamentals/revenue_parts.py`). Three gaps were left from its review:

1. **"Adds up" hides how loose it was (item 2, gatekeeper).** A split adds up when its members' sum is within half a rounding unit per member, plus one for the total, of the axis total (`find_split`). The rounding unit is the axis's coarsest stated `dcml`. When one member is filed rounded to hundreds of millions, the allowance grows with it: P&G's FY2025 regions, 42,700M + 41,600M = 84,300M against 84,284M, pass at `dcml` −8 with an allowance of 150M. `adds_up: true` alone says nothing of that.
2. **Rows Warren never reads are not counted (item 4, explainer and gatekeeper).** The #472 design doc (rule 4) promised a count. Two kinds are silent today:
   - a row whose period end and length match no fiscal period Warren reads revenue for, as of the date (no label, so no period shows it);
   - a row whose dimension hash has no row in the SEC file's `dim` table, so its axes are unknown; `load_file` drops it before it is stored.
3. **A test reads the real clock (item 5, gatekeeper).** `test_the_default_date_is_the_last_day_ended_in_new_york` calls `revenue_parts` without `now`, so it depends on the day CI runs.

Items 3 (chance subtotals, needs the filing's presentation file), 6 (segment × region pairs) and 7 (app notes) stay on #680.

## Plan

**Step 0. This doc.**

**Step 1. The allowance beside "adds up"** (`revenue_parts.py`, tests).

Each axis in the output gains two fields, next to `adds_up`:

- `tolerance`: the most the split's sum may differ from the axis total and still add up, in the result's currency: half the axis's rounding unit (`decimals`) for each member in the split, plus one for the total. `null` when the axis does not add up (no split, no total, or over 20 members).
- `split_difference`: the axis total less the split's sum, signed as `gap` is (total minus members; product lead), in the currency; `null` when `tolerance` is. Always within ± `tolerance`. (`gap` stays 0.0 when the axis adds up.)

The rule is the round-to-nearest interval test of XBRL Calculations 1.1 (each figure stands for ± half its last rounded digit; the check passes when the ranges overlap), but at the axis's coarsest stated precision for every figure, not each figure's own; so it is looser than the standard (professor). `tolerance` states the allowance Warren used, not the standard's. Truncating filers (Calc 1.1's other mode) are not handled; none is known among the eight.

**Limit, kept on purpose: a derived fourth quarter** (analyst, blocking, answered by stating it). A derived member is FY − Q1 − Q2 − Q3, so honest rounding can reach four times the allowance; the total check already uses 4× (`_axis_dict`), but `find_split` does not. Widening the split search to 4× would change which derived quarters add up, a change of results with its own review; this item only shows the allowance in use. On derived axes the output says so with `tolerance_basis` `derived_one_unit_per_figure` (filed axes: `filed`); the 4× question goes to a new backlog issue.

`find_split` is unchanged; a new helper gives the allowance for a split of a given size, and `find_split` uses it, so the two cannot drift apart. No number Warren computes changes.

Tests: hand-worked cases checked against a formula written apart from the code (professor, analyst): two members at −6 (1.5M), the P&G FY2025 case (2 regions at −8: allowance 150M, difference −16M), Apple's five products at −6 (3M); an axis that does not add up (both `null`); a derived fourth quarter (the filed rule's allowance, `tolerance_basis` `derived_one_unit_per_figure`); an edge test that the allowance `find_split` applies is the one reported (Apple's products add up at exactly `tolerance` off, and nothing adds up one dollar past it); the existing Hypothesis property keeps any chosen split within the allowance.

Exit: every axis on the eight companies' last five years has both fields, and the difference never exceeds the allowance.

**Step 2. Rows with unknown axes, kept as counts** (migration `0025_revenue_part_skips.sql`, `load_file`, tests).

New table `revenue_part_skips` (`source_file`, `cik`, `accession_no`, `filed_at`, `period_end`, `quarters`, `reason`, `rows`; key `source_file`, `accession_no`, `period_end`, `quarters`, `reason`). `load_file` writes one row per filing, period and reason for the `num` rows it drops because their hash has no `dim` row (`reason` `unknown_dimensions`); it counts after the same deduplication as stored rows (lowest `iprx`), and an accession already loaded from another file is skipped whole, as today. Loading a file again replaces its counts, so a reload is safe and gives the same counts. Only counts are kept, not the rows: their axes are unknown, so nothing could show them.

Existing data: re-running `python -m domains.fundamentals revenue-parts fetch` reads the cached filtered files (their `num` rows still hold the dropped rows) and fills the table; no new download. The migration is additive.

Tests: a file with a hash missing from `dim` stores nothing for it and counts it once per filing and period; a second load gives the same count; an accession loaded from another file adds no count; the migration test pins the table.

**Step 3. The counts in the output** (`revenue_parts.py`, `__main__.py`, tests).

- Each period in the output (`revenue_parts` and each of `revenue_parts_series(...).periods`) gains `not_read`: `{unknown_dimension_rows}`, the facts (after the `iprx` deduplication) whose axes are unknown, in the newest filing on or before `as_of` that reports the period, the same filing `left_out` reads (analyst 2), matched as shown rows are (same length, period end within 7 days). Diagnostic, not for students (product lead 3).
- `revenue_parts` and `revenue_parts_series` gain a top-level `rows_outside_fiscal_periods` (product lead 4: `unlabelled` reads like a member label): `{rows, filings, periods: [{period_end, quarters, rows, filings}]}`, the company's stored facts filed on or before `as_of` whose period end and length match no fiscal period Warren reads revenue for on that date (`warren_periods`, the 7-day rule), newest period first; `filings` counts distinct accessions, since one unmatched period repeats as a comparative in later filings (analyst 3). Company-wide, because such a row belongs to no period the call returns. A period ignored on purpose (a quarter of a year outside the series window) is not counted: it has a label.
- **What the counts do not cover** (analyst 4). The download filter already drops rows with three or more axes, company-extension tags, nine-month and half-year columns and co-registrant rows before anything is stored; those are not counted here. Rows the SEC flags as a cut-short segments text (`segt` 1) are stored and read as if whole today; counting or refusing them is a new backlog issue (analyst 5).
- The command prints the allowance (`adds up within 150M, off by +16M`), the unknown-axis count when above zero and the unlabelled count.

Tests: a stored row two weeks from any period end is counted under `rows_outside_fiscal_periods`, one 5 days away is read; a row filed after `as_of` is counted in neither; `not_read` counts only the period's own skips.

Exit: the counts on the eight companies are in Results, with one filing cited for each kind of unmatched period (analyst 8).

**Step 4. The fixed clock** (tests only). The default-date test passes `now` at a fixed instant (2026-11-30 03:00 UTC, still 2026-11-29 in New York) and checks `as_of` is 2026-11-28, the last day ended there; the series call agrees. A second test checks the default `now` is timezone-aware (the bug v0.10.76 fixed) without asserting any date.

**Step 5. Results on the eight companies, review notes, docs.** Run the series on each company as of 2026-11-30, report the largest allowances, the counts, and update `docs/team-sync.md` and `docs/versions.md` on merge.

## Alternatives considered

- **Tighten the allowance instead of showing it** (one half-unit per member at that member's own rounding, not the axis's coarsest). Closer to what each figure states, but it changes which splits add up today, which is a separate decision with its own results; showing the allowance first lets the app and the next review see how often it matters. Left on #680.
- **Store the dropped rows with `segments` marked unknown.** It would let a later rule use them, but every read would have to filter them out, and nothing can use a row whose axes are unknown. Counts are enough.
- **Count unlabelled rows per period.** They belong to no period by definition; a company-wide count with their period ends is the honest place.

## Results (Step 5)

All eight companies, the last five fiscal years, as of 2026-11-30 (`revenue_parts_series`), after re-reading the 45 cached files (`revenue-parts fetch`, no new download):

| Company | Axes | Add up | Of which derived Q4 | Widest allowance against the total | Unknown-axis facts | Facts outside fiscal periods |
|---|---|---|---|---|---|---|
| Apple | 50 | 50 | 8 | 3.0M, 0.004% (FY2023Q3 segments) | 0 | 0 |
| Microsoft | 61 | 61 | 10 | 5.5M, 0.011% | 0 | 0 |
| Walmart | 24 | 13 | 0 | 2.0M, 0.001% | 0 | 0 |
| Coca-Cola | 68 | 58 | 10 | 4.5M, 0.044% | 0 | 0 |
| P&G | 24 | 9 | 1 | 150M, 0.183% (FY2023 regions) | 0 | 2 (2 filings) |
| J&J | 46 | 46 | 6 | 2.5M, 0.013% | 0 | 0 |
| Caterpillar | 61 | 40 | 4 | 2.5M, 0.018% | 0 | 0 |
| Exxon | 30 | 26 | 4 | 5.0M, 0.005% | 0 | 0 |

- **The allowance.** No split's difference exceeds its allowance (by construction, and checked). Only P&G's yearly regions are coarse: filed at −8, allowed 150M, off by +6M, +39M, −16M and +32M for FY2023–FY2026 (signed as `gap`, total minus members). Every other axis is allowed at most 5.5M. So the loose check matters for one company and one axis today.
- **Unknown axes: none.** No file in the 45 gives a row whose hash is missing from its `dim` table, as the analyst expected (the SEC builds `dim` from the hashes `num` uses). The count stays as a guard.
- **Outside Warren's fiscal periods: two facts, one kind.** P&G's 10-Qs filed 2019-01-23 (0000080424-19-000014) and 2019-04-23 (0000080424-19-000031) tag the Merck consumer health business's yearly sales, about 1,000M, under `BusinessAcquisition`, for calendar 2018 and 2017; P&G's year ends in June, so the 12 months to December match no period. They are not revenue parts, and nothing was lost.

## Review notes

- **Explainer.** Gaps answered in the text: which allowance a derived quarter reports, the member count used (the split's), the count unit (facts after deduplication), the scope of `not_read` (the newest filing), the 7-day match for unmatched periods. The migration is 0025, the next free number.
- **Analyst.** Blocking 1 (derived-quarter allowance understated) answered by stating it and naming the basis, with a backlog issue for the 4× split search; 2, 3, 4, 7, 8 taken; 5 (`segt`) and 6 (allowance as a share of the total, a coarse-rounding flag) to backlog.
- **Professor.** GO. Calc 1.1 cited, the looser coarsest-precision rule and truncation stated; hand-worked tests apart from the code; lesson idea: the allowance grows with members and with coarse rounding, so a big allowance is a weaker check.
- **Gatekeeper, PR #689 first pass: NO-GO** on the Results signs for P&G (reversed in the doc, not the code), fixed. Ideas taken: the edge test asserts nothing adds up past the allowance; a filing loaded from two files (possible only when all its facts have unknown axes, so nothing marks it known) is counted once, by taking the larger count per filing and period.
- **Product lead.** Blocking 1 (sign opposite to `gap`) fixed; rename to `rows_outside_fiscal_periods` taken; counts marked diagnostic; card B wording corrected.

## Files to change

`domains/fundamentals/revenue_parts.py`, `domains/fundamentals/__main__.py`, `shared_kernel/migrations/0025_revenue_part_skips.sql`, `tests/fundamentals/test_revenue_parts.py`, `tests/shared_kernel/test_migration_0025.py`, this doc, `docs/versions.md`, `docs/team-sync.md`.

## Product impact

Serves brief Q1 and Q2 (what a company sells and where, from its filings) on card B of the revenue parts screen (`docs/designs/f2-revenue-parts.md`, branch `f2-revenue-parts`). Adds, renames or removes nothing the app reads today; it adds:

- per axis `tolerance`, `split_difference` (money, in `currency`, or `null`; `split_difference` signed as `gap`) and `tolerance_basis` (`filed` or `derived_one_unit_per_figure`, or `null`);
- per period `not_read.unknown_dimension_rows` (int ≥ 0), diagnostic;
- top-level `rows_outside_fiscal_periods` (`rows`, `filings`, `periods[]`), diagnostic.

Card B uses none of these today (product lead 2); they are offered for a later card. A sentence such as "adds up within rounding of 150M" would be a new app sentence, and a difference under 0.5M shows as 0 at the card's whole millions, so the app should not print "off by 0" (product lead 5).
