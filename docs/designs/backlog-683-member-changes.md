# Backlog #683: each revenue part's change against a year earlier

Issue: https://github.com/sonderbot-ar/warren/issues/683 (front-end request) · Branch `backlog-683-member-changes` · Version v0.10.81 when merged.

Status: Done (dec.02.2026). Merged as v0.10.81 (PR #695, merge `e5c3e7d`); gatekeeper GO after one NO-GO (renamed members, fixed); CI green (3,280 passed). Follow-ups #696.

## Problem

v0.10.76 (#472) splits revenue by segment, product and region for any quarter or year, point in time (`domains/fundamentals/revenue_parts.py`). The owner asked (nov.19.2026, `docs/product/owner-notes.md`) that a cell's chart show the drivers behind its movements. Card B's revenue-parts box can show the parts, but saying *which part moved the total* needs each part's change, and the app computes no number (Decision 9, standing rule). The front-end asks (#683): for each member, its change against the same fiscal quarter a year earlier (or the year before, for a fiscal year), in money, in percent, and its share of the axis total's change, with a code when a value is missing or the member set changed.

## Plan

**Step 0. This doc.**

**Step 1. The change, in `revenue_parts` and `revenue_parts_series`** (`revenue_parts.py`, `financial_math.py`, tests).

1. **The period compared.** Same fiscal period, previous fiscal year (FY2025Q2 against FY2024Q2; FY2025 against FY2024), Warren's own labels, as of the same `as_of`. In a series, the year before the first year shown is read for the comparison only and not returned.
2. **One table first (analyst's blocker).** A 10-K gives three years and a 10-Q the same quarter a year earlier, so the pair is taken from the newest filing (as of the date) that gives this period's split *as shown* (same tag, same members, each value within rounding) and the year earlier beside it: one table, one basis (`same_filing` true). Only when no filing does (a derived Q4, or a split recast since) is the year earlier read on its own, by the usual rules (newest filing, a derived Q4 derived the same way). Then:
   - a recast on the axis (any filed period whose split moved, `_recasts`, the rule derived Q4s already use) between the two filings' dates (a derived Q4's presentation cut-off stands for its filing date) means the parts are on different bases: `previous_basis_differs` with the recast dates, and no part's `amount`, `growth`, `contribution` or `share_of_change` (`previous_value` is kept, the total's change too). Microsoft's fiscal-2025 segments keep their names across the recast; without this its Productivity and Business Processes would show about +50%;
   - otherwise `previous_from_other_filing` with both filing dates, and the numbers.
3. **Renames.** A year-earlier member renamed since (a relabel the engine already finds, `_renames`: same value, new name) is compared under its new name, with `member_renamed`.
4. **Each axis gains `change`**, always a dict: `previous_period`, `previous_period_end`, `previous_filing` (as `filing`: for a derived quarter, the year's 10-K, as on `filing`), `previous_derived_from` and `previous_presentation` (a derived year-earlier quarter's four values and cut-off, as `derived_from` and `presentation`, so the app's *Fuente* panel opens the year-earlier figure too; `null` otherwise; product lead), `same_filing` (`null` when either side is derived), `previous_total` (the year earlier's axis total, the filed figure of the split's tag, as `total`; not Warren's revenue), `total_change` (`total` − `previous_total`), `total_growth` (fraction), `parts_add_up` (true when both periods' splits add up with the same members and no recast between: then the in-split members' contributions sum to `total_growth` and their shares to 1), `added`, `removed` (member names in one period only), `removed_members` (`[{member, previous_value}]`) and `notes`. With no year-earlier period in Warren every number is `null` and `notes` holds `no_previous_period`; with no split on the axis that year, `no_previous_axis`. The axis's own `notes` do not change.
5. **Each member gains `change`**: `previous_value`, `amount` (value − previous value, in `currency`), `growth` (amount ÷ previous value), `contribution` (amount ÷ previous total: 0.03 is 3 points of the total's growth), `share_of_change` (amount ÷ total change: 0.5 is half of it), `previous_derived_from` (a derived year-earlier member's four values, else `null`), `notes`. `growth`, `contribution`, `share_of_change` and `total_growth` are fractions. `change` itself is `null` (not a dict of nulls) for a member the axis reports only now, or when the axis has no year earlier.
6. **Codes, never a made-up number** (all `{code, params}`, as every note in this module; listed in `CHANGE_NOTE_CODES`). Member: `previous_not_positive` (no growth over a zero or negative base). Axis change: `no_previous_period`, `no_previous_axis`, `previous_basis_differs` (params `{read_on, previous_read_on, recasts}`, dates), `previous_from_other_filing` (`{read_on, previous_read_on}`), `member_renamed` (also on the renamed member's own `notes`; params `{member, filed_as}`), `no_previous_total`, `previous_total_not_positive` (no total growth, no contributions), `total_change_within_rounding` (no shares: the total moved less than the two totals' rounding, half a unit each and four for a derived total, the factor `_axis_dict` uses), `members_change` (members added or removed, so the parts do not cover the change), `split_not_in_both` (one period's parts do not add up to its total, Exxon's segments gross of intersegment sales: shares and contributions need not sum), `offsetting_changes` (an in-split member moved against the total or by more than all of it, share below 0 or above 1; professor 1).
7. **Subtotals.** A confirmed subtotal (Apple's Product) gets its own `change` like any member; it is never in a split, so `parts_add_up` and the sums never count it twice. The app leaves it out of any sum as it does today.
8. **The arithmetic** goes through `financial_math`: `difference`, `growth`, `growth_contribution`, and a new `share_of_change(part_change, total_change)` (raises on zero). Adding and subtracting filed figures stays the only arithmetic in `revenue_parts.py`.

Tests: the comparative column of the period's own filing (amounts, growths, contributions summing to the total's growth, shares summing to 1, `offsetting_changes`); the pair from an older filing that shows this split unchanged, and not once a later recast changed it; another filing with no recast between; a recast between the two filings (no part changes, the total's change kept); a recast filed after `as_of` not seen; a renamed member; a new and a removed member with a flat total; a part from zero; parts that do not add up in one period; no year-earlier split; the first year; the series reading the year before its first year and not returning it, equal to the single call. Hypothesis: shares sum to 1 and contributions to total growth for parts that add up.

Exit: on the eight companies, last five fiscal years as of 2026-11-30, every axis with `parts_add_up` and no member change has contributions that sum to `total_growth` within rounding; the Microsoft segments the analyst named are flagged; the Results count each case.

**Step 2. Results on the eight companies, review notes, docs.**

## Results (Step 2)

All eight companies, the last five fiscal years, as of 2026-11-30 (`revenue_parts_series`, restored snapshot of dec.01.2026): 364 axis-periods. Re-run after the gatekeeper's fix (both sides under their newest names).

| Year earlier read from | Axis-periods | Part changes given |
|---|---|---|
| a filing that shows this period's split unchanged beside it (`same_filing`) | 246 | yes |
| another filing, no recast between (`previous_from_other_filing`) | 25 | yes |
| a derived fourth quarter on one or both sides, no recast between | 41 | yes |
| across a recast (`previous_basis_differs`) | 42 | no (total's change only) |
| no split on the axis a year earlier (`no_previous_axis`) | 10 | no |

- **The exit check.** 265 axis-periods have `parts_add_up` and no member change; in all 265 the members' contributions sum to the total's growth within rounding (0 failures).
- **Microsoft, the analyst's case.** Every Microsoft segment period read across the FY2025 recast (first shown 2024-10-30) is flagged (FY2023, FY2024 Q1–Q4); FY2025 Q1, read from its own 10-Q beside the recast year earlier, gives Productivity and Business Processes +12.3%, Intelligent Cloud +20.4% and More Personal Computing +16.8%, as Microsoft reported them on the new basis. The other flags: Walmart (2025-03-14, 2026-05-29), Coca-Cola (2025-05-01, 2026-04-30), J&J (2022-04-29, 2023-10-27), Caterpillar (2025-02-14, 2026-02-13), P&G (2026-10-22), Microsoft's product lines (2023-10-24).
- **Notes.** `offsetting_changes` 129, `split_not_in_both` 60, `member_renamed` 44 (a member compared under a name it was filed under differently a year earlier: Microsoft's Gaming and XBOX, J&J's Pharmaceutical and Innovative Medicine, Caterpillar's Machinery, Energy and Transportation and Machinery, Power and Energy, P&G's and Walmart's segment tags, Coca-Cola's Pacific), `members_change` 39, `previous_not_positive` 10 member-periods. Apple and Exxon have no recast in the window.

## Review notes (design review)

- **Analyst (NO-GO, one blocker, accepted).** A year earlier read from an older filing can sit on the other side of a reorganisation that keeps the member names (Microsoft fiscal 2025, recast in an 8-K the notes data never sees). Fixed by plan items 2 and 3: the pair from one table first, else a recast check that withholds part changes. Suggestions taken: `split_not_in_both`, renames applied, `previous_total` defined, subtotal wording fixed. Not taken: a `period_length_differs` code for 53-week years (Apple FY2023 Q1, 14 weeks; Coca-Cola Q1 2025, two fewer days): the stored rows carry the period end only, not its start, so the length needs the facts layer's own period dates; backlog.
- **Professor (GO).** Contribution is the standard "points of growth" measure (BEA FAQ 80); growth over a positive base only (Damodaran, *Investment Valuation*, ch. 11); comparing with the restated year earlier follows ASC 280-10-50-34. Taken: `offsetting_changes`; the reported-not-organic note in *Product impact*; the garbled subtotal line rewritten; a separate code when bases differ (`previous_basis_differs`). Backlog: a worked example in the student lesson.
- **Gatekeeper (NO-GO, one blocker, fixed).** Only the year-earlier side was renamed to the newest names, so a table filed under the old names on both sides (Walmart FY2024 Q1, Caterpillar FY2025 Q3; 157 member-periods) showed false added and removed members and no changes. Both sides now go under their newest names (`_newest_names`), with a test of that case (it failed before the fix). Also taken: a pair's two columns must use one tag. Noted: `docs/versions.md` and `docs/team-sync.md` are recorded after the merge, as for v0.10.80.
- **Product lead (one blocker, accepted).** A derived year-earlier quarter had no source for the *Fuente* panel: `previous_derived_from` and `previous_presentation` added, tested. Also taken: units stated as fractions, params named for each code, `member_renamed` on the member too, a new member's `change` is `null`. On "which part explains most" under `offsetting_changes`: the app ranks by `contribution` as given (largest absolute first) and names the sign; it computes nothing. Correction taken: the screen is card C of the Q5 answer, and Q10 (Microsoft after Activision) is where "reported, not organic" matters most.
- **Explainer (14 guesses).** Answered in the plan: which rule reads the year earlier (2), `same_filing` for derived quarters (`null` filing, 4), shapes of `change` and notes (4, 6), `previous_total` (4), subtotals (7), the rounding allowance (6), how the series reads the year before (1).

## Alternatives considered

- **Previous quarter instead of a year earlier.** Most of the eight companies are seasonal (Walmart's Q4, Apple's December quarter), so a sequential change mostly measures the season. The issue asks for a year earlier; that is how filers discuss segment results (MD&A).
- **Share of change only.** It explodes when the total barely moves (a member up 100M while the total moves 5M is a share of 20). `contribution` (change ÷ previous total, points of growth) is the measure analysts use for "what drove growth" and is always bounded by the parts; both are given, and the share is refused only inside rounding.
- **Compute in the app.** Against the standing rule: the app computes no number.
- **Compare the first-reported year-earlier figures** (the split as filed a year ago). It mixes bases after a reorganisation; the newest presentation as of the date is the like-for-like one, and `same_filing` says when it is the same table.

## Files to change

`domains/fundamentals/revenue_parts.py`, `domains/analysis/financial_math.py`, `tests/fundamentals/test_revenue_parts.py`, `tests/analysis/` (the new function), `docs/team-sync.md`, `docs/versions.md`.

## Product impact

Serves brief Q5 (what moved revenue): card C can name the member that explains most of the change, in points of growth, with its source filings. **Adds** `change` on every axis and member of `revenue_parts` and `revenue_parts_series(...).periods[]`, and the codes above. Nothing renamed or removed; no stored number changes. The app should show `contribution` as "puntos de crecimiento" and `share_of_change` only beside it, say when `same_filing` is false that the year-earlier split comes from another report, and show no part's change when `previous_basis_differs` ("la empresa reorganizó sus segmentos entre los dos reportes"). Changes are as reported, not organic: they include currency moves and acquisitions or sales of businesses, which the filings' MD&A often separates; the student lesson should say so (professor 2).
