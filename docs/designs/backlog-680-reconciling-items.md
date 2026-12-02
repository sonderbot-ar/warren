# Backlog #680 item 6: segments that reconcile to revenue, and a code when they do not

Issue: https://github.com/sonderbot-ar/warren/issues/680 (item 6 of the #679 follow-ups, and the front-end's engine need 4 in `docs/designs/f2-revenue-parts.md`; items 1–5 merged as v0.10.78–v0.10.80) · Branch `backlog-680-reconciling-items` · Version v0.10.83 when merged.

Status: In progress (dec.02.2026).

## Problem

Since v0.10.76 `revenue_parts` splits revenue by segment, product and region. When an axis's members do not add up to its total, the axis has `adds_up: false` and a `gap` (total minus the members), and nothing says why. The front-end hides any segment split whose gap is over a tenth of its total, its own display rule, and asked for "a code on an axis whose split does not reconcile, so the app stops applying its own display rule" (`f2-revenue-parts.md`, engine need 4).

On the eight companies, last five fiscal years, as of 2026-11-30, every axis that does not add up is a **segment** axis (script on the dec.01.2026 snapshot):

| Company | Periods | Gap | What the filing says (newest 10-K) |
|---|---|---|---|
| Caterpillar | 18 of 20 | −110% to −112% of revenue (FY2025: −75,309M against 67,589M) | Two errors of ours. (a) CAT tags each segment three ways on `ConsolidationItems`: `OperatingSegments` (sales including sales to other segments, Power & Energy 32,201M), `IntersegmentElimination` (−5,058M) and `OperatingSegmentsExcludingIntersegmentElimination` (sales to outside customers, 27,143M). Warren reads the first, except for Power & Energy, which also has a one-axis row (27,143M), so it mixes the two. (b) `ReportableSegmentAggregationBeforeOtherOperatingSegment` (the sum of the four reportable segments) is not seen as a subtotal, because on the gross figures the sum does not hold. With outside sales, the five segments add to 68,394M; the filing's `ConsolidationItems=CorporateNonSegment` row (−805M) brings it to 67,589M exactly. |
| Coca-Cola | 10 | −1.2% to −2.8% (FY2025 −865M) | `ConsolidationEliminations` −1,009M and `CorporateNonSegment` +144M: −865M exactly. (A third row, `MaterialReconcilingItems` 48,806M, is the five segments' sum.) |
| P&G | 15 | +0.6% to +1.4% (FY2026 +920M) | `CorporateNonSegment` +919M (one million of rounding). |
| Walmart | 11 | under 0.01% (FY2026 +36M) | No reconciling row filed on the split's tag. |
| Exxon | 4 | 100% | Its segments are filed only on segment × region pairs; the one member left (Corporate and Financing, 9M) is not a split. |

So the gap is, in four companies of five, an amount the filing itself states: ASC 280-10-50-30 requires a reconciliation of the segments' revenue to consolidated revenue, and filers tag those reconciling items on the `ConsolidationItems` axis alone. Warren stores those rows already and lists them in `left_out`.

## Plan

**Step 0. This doc.**

**Step 1. Outside sales before sales including other segments** (`revenue_parts.py`, `shown_axis` and `_filing_view`, tests).

A two-axis row on `ConsolidationItems=OperatingSegmentsExcludingIntersegmentElimination` counts for the other axis's member, like an `OperatingSegments` pair today (rule 1). When a filing gives one member in more than one form on the split's tag, the reading takes, in order: the one-axis row; the outside-sales pair; the `OperatingSegments` pair. The order no longer depends on the order rows are stored in.

`member_forms_disagree` (today raised only when an `OperatingSegments` pair is met before a one-axis row that differs, so it depends on row order) is raised whenever the one-axis row and the `OperatingSegments` pair differ, unless the outside-sales pair equals the one-axis row: then the difference is sales to other segments, which the filing states, not a disagreement.

Why: segment revenue that adds up to consolidated revenue is revenue from outside customers (ASC 280-10-50-22a; sales to other segments, 50-22b, are eliminated on consolidation). Reading the gross figure stacks sales the company made to itself.

Tests: CAT-like rows (one-axis, gross and outside-sales pairs, in every storage order) read outside sales; the gross pair alone is still read when nothing else is filed; `member_forms_disagree` is order-independent and silent when the outside-sales pair explains the difference; a four-segment aggregate equal to the outside sales is a confirmed subtotal across two years.

Exit: Caterpillar FY2025's segment axis has the five segments at outside sales and the aggregate as a confirmed subtotal, gap −805M.

**Step 2. The filing's reconciling items** (`revenue_parts.py`, tests).

1. **Read.** For a segment axis, the filing's *reconciling items* are its one-axis `ConsolidationItems=<item>` rows on the split's tag for the period, other than `OperatingSegments` and `OperatingSegmentsExcludingIntersegmentElimination` (those are segment sums, not reconciling items). Product and region axes have none: ASC 280 reconciles segments.
2. **Match.** When the axis has a total and does not add up, the largest set of items whose sum equals the gap, within half a rounding unit per figure (each member counted in the gap, each item, and the total; the same rule as the split search, `split_tolerance`, at the coarsest stated precision of the members, the items and the total). Ties go to the first set in name order. KO's `MaterialReconcilingItems` (the segments' own sum) can never match a gap of a few percent.
3. **A derived fourth quarter** gets items derived the same way as its members: FY − Q1 − Q2 − Q3, for each item all four splits' filings give; an item missing from any of the four is left out.
4. **Output.** Each axis gains:
   - `reconciling_items`: every item the filing gives (`[{item, value, in_reconciliation}]`, largest first; `[]` on a product or region axis, or when none is filed);
   - `reconciled`: `null` when the axis adds up or has no total; `true` when a set of items explains the gap; `false` otherwise.
   
   And one axis note, always when `reconciled` is not `null`:
   - `split_reconciled` `{axis, gap, items: [{item, value}]}`: the members and the named items add up to the total; the gap is those items (corporate revenue, eliminations);
   - `split_not_reconciled` `{axis, gap, total, gap_share, items_filed}`: no set of filed items explains it; `gap_share` is gap ÷ total (`financial_math.ratio`), `items_filed` the item names given (often none).

`gap`, `adds_up` and every other field keep their meaning: the gap is still total minus the members.

Tests: KO-like (eliminations and corporate explain the gap; the segments' sum row is filed but not used); P&G-like within one rounding unit, and one dollar past it is `split_not_reconciled`; Walmart-like (no items) is `split_not_reconciled` with `items_filed: []` and its share; a product axis gets `reconciling_items: []` and no note; an axis that adds up gets `reconciled: null`; a derived Q4 with items in all four parts reconciles, and with an item missing in one part leaves it out; a row filed after `as_of` is not read (point in time); the property test: whenever `reconciled` is true, members + chosen items = total within the stated allowance.

Exit: on the eight companies, last five years as of 2026-11-30, every segment axis that does not add up carries one of the two codes; Caterpillar, Coca-Cola and P&G reconcile; Walmart and Exxon do not, with their gap share.

**Step 3. Results on the eight companies, review notes, docs.**

## Alternatives considered

- **A share threshold in the engine (a gap over a tenth is "does not reconcile").** It moves the app's display rule into the engine without a reason from accounting. The filing's own reconciling items are evidence; the share is given so the app can still show size.
- **Make the reconciling items members of the split.** Then every segment axis would "add up", and a student would see "Corporate" as a segment. ASC 280 keeps them apart, and so does the app's chart: they stay a separate list.
- **Exxon's segment × region pairs (the rest of item 6).** A segment's revenue would be the sum of its US and non-US pairs, only when both are filed. It needs a rule for which pairs complete a member (Johnson & Johnson's franchises sit on other pairs, 275 rows left out). Left in #680 item 6 for a later item; Exxon keeps `split_not_reconciled`, which is true.
- **Prefer `OperatingSegments` (gross) and subtract the elimination pair.** The same number when all three are filed, but two figures and their rounding where the filing gives one.

## Files to change

- `domains/fundamentals/revenue_parts.py`: `shown_axis`, `_filing_view` (forms order, items), `AxisView.items`, `_subtract` (derived items), `_axis_dict` (match, fields, notes), module docstring rules 1 and 9.
- `tests/fundamentals/test_revenue_parts.py`: the tests above.
- `docs/team-sync.md`, `docs/versions.md`, `docs/build-plan.md` on merge.

## Product impact

For the brief's Q5 (what does Apple sell, and where) on card B's revenue-parts box (`docs/designs/f2-revenue-parts.md`):

- **Engine need 4 answered.** Every segment axis that does not add up now says why: `split_reconciled` (the difference is the corporate and elimination items the filing itself states, named, with amounts) or `split_not_reconciled` (Warren cannot explain it; with the gap's share). The app can drop its over-a-tenth rule: draw the bar when `adds_up` or `reconciled`, and show the reconciling items as a separate line under the bar, never as a segment.
- **Caterpillar's segments change values**: outside sales, not sales including other segments (Power & Energy 27,143M in FY2025, unchanged; Construction 24,800M, was 25,060M; Resource 12,185M, was 12,474M; All Other 46M; the four-segment aggregate becomes a confirmed subtotal). Changes over the year (v0.10.81) follow. Its bars, hidden today, can be shown.
- **New codes for the app's catalogue**: `split_reconciled` and `split_not_reconciled`, with the params above. Suggested sentences: "Los segmentos suman X; la diferencia con el total son partidas que el reporte concilia aparte (corporativo, eliminaciones)" and "Los segmentos no cuadran con el total por X (Y % del total); el reporte no dice por qué".
- **A lesson idea**: what a reconciling item is (ASC 280), with Coca-Cola's eliminations and Caterpillar's sales to its own segments.
- Nothing is removed or renamed; no stored number or valuation changes (revenue parts feed no run).

## Results

(Step 3.)

## Review notes

(Design review.)
