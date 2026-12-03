# Backlog #680 item 6: segments that reconcile to revenue, and a code when they do not

Issue: https://github.com/sonderbot-ar/warren/issues/680 (item 6 of the #679 follow-ups, and the front-end's engine need 4 in `docs/designs/f2-revenue-parts.md`; items 1–5 merged as v0.10.78–v0.10.80) · Branch `backlog-680-reconciling-items` · Version v0.10.83 when merged.

Status: Done (dec.02.2026). Merged as v0.10.83 (PR #702, merge `27b62e5`); gatekeeper GO; CI green. Follow-ups in #703 (an axis over 20 members gets no code yet; `reconciling_items` is in signed order, highest first).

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

`member_forms_disagree` (today raised only when an `OperatingSegments` pair is met before a one-axis row that differs, so it depends on row order) is raised, on the split's tag, whenever the one-axis row and the `OperatingSegments` pair differ, unless the difference is the sales to other segments the filing states: the outside-sales pair equals the one-axis row, or the gross pair plus the member's own `IntersegmentElimination` pair does (Caterpillar's All Other, 327M − 281M = 46M; analyst).

Why: the reconciliation of ASC 280-10-50-30(a) runs from the reportable segments' total, which often includes sales between segments, to consolidated revenue, with the eliminations as a reconciling item (Coca-Cola does it this way). Caterpillar files both, and the outside-sales figure (ASC 280-10-50-22(a); 50-22(b) is sales to other segments, disclosed when the chief operating decision maker reviews them) is the one that adds up without a second figure. So a split can be on either basis; each axis says which (`outside_sales`, professor 1).

Tests: CAT-like rows (one-axis, gross and outside-sales pairs, in both storage orders) read outside sales; the gross pair alone is still read; `member_forms_disagree` is order-independent, and silent when the outside-sales pair or the elimination pair explains the difference; a four-segment aggregate equal to the outside sales is a confirmed subtotal across two years.

Exit: Caterpillar FY2025's segment axis has the five segments at outside sales and the aggregate as a confirmed subtotal, gap −805M.

**Step 2. The filing's reconciling items** (`revenue_parts.py`, tests).

1. **Read** (`_reconciling_items`). For a segment axis, the filing's *items* are its one-axis `ConsolidationItems=<item>` rows on the split's tag, in the same filing and period, other than `OperatingSegments` and `OperatingSegmentsExcludingIntersegmentElimination`. Product and region axes have none: ASC 280 reconciles segments. `item` is the FSN member name as filed (`CorporateNonSegment`).
2. **Roles** (`item_roles`, analyst blockers 1 and 2). Not every filed item can explain the gap:
   - `segments_sum`: equal, within the members' allowance, to the sum of the members counted in the gap (Coca-Cola's `MaterialReconcilingItems`, 48,806M);
   - `netted_in_outside_sales`: `IntersegmentElimination` when some member is read at outside sales (it is already netted out);
   - `sum_of_items`: equal to the sum of two or more other items (not `segments_sum`), and at least as large in size as each of them, since a total is the largest of what it adds (Caterpillar's `EliminationsAndReconcilingItems` −6,693M = −805M − 5,888M). The size test keeps Caterpillar's Q2 2025, whose later 10-Q gives the eliminations as +1,479M (its own 10-Q: −1,497M): corporate −192M = −1,671M + 1,479M there is chance;
   - `reconciling`: every other item. Only these are matched.
3. **Match** (`reconcile`). When the axis has a total and does not add up: the largest set of `reconciling` items whose sum equals the gap, within half a rounding unit per figure (each member counted in the gap, each item in the set, and the total), at the coarsest stated precision of members, total and items. The whole set is tried first and a smaller set only when it does not match (professor 3); ties go to the first set in name order. The set is reported item by item (`in_reconciliation`), so a student sees what was left out.
4. **A derived fourth quarter** gets items derived like its members, FY − Q1 − Q2 − Q3, for each item all four splits give; an item missing from any of the four is dropped and named.
5. **Output.** Each axis gains:
   - `outside_sales`: true when any member is read from its outside-sales pair;
   - `reconciled`: `null` when the axis adds up or has no total; `true` when a set of items explains the gap; `false` otherwise (any kind of axis);
   - `reconciling_items`: every item filed, highest value first, each `{item, value, in_reconciliation, role, derived, filing, derived_from}` (`filing` for a filed item, the members' filing; `derived_from` the four values and filings for a derived one, as a member's; front-end lead 4).

   And one axis note whenever `reconciled` is not `null`:
   - `split_reconciled` `{axis, gap, members_sum, items: [{item, value}]}`;
   - `split_not_reconciled` `{axis, reason, gap, members_sum, total, gap_share, items_filed, unread_members, items_dropped}`, `gap_share` = gap ÷ total (`financial_math.ratio`, `null` unless the total is positive). `reason`, most specific first (`UNRECONCILED_REASONS`, front-end lead 2 and 5):
     - `members_not_read`: the filing gives members of this axis only on pairs Warren does not read (`unread_members`: Exxon's Upstream, Energy Products…; Caterpillar's 2021–2022 sub-segment axis);
     - `q4_item_missing`: a derived quarter, an item one of the four parts does not give (`items_dropped`);
     - `items_do_not_match`: reconciling items are filed and no set is the gap;
     - `no_items_filed`: none is filed on the split's tag (Walmart).

`gap`, `adds_up` and every other field keep their meaning.

Tests: Caterpillar-like (outside sales, the aggregate confirmed, corporate reconciles, the total row and netted eliminations not used, each item's filing); Coca-Cola-like (eliminations and corporate; the segments' sum row has its role and is not used); the allowance at its edge and one dollar past it; the whole set first; Walmart-like `no_items_filed` with its share; `items_do_not_match`; Exxon-like `members_not_read` naming the member; a product axis has no items and gets `split_not_reconciled`; an axis that adds up gets `reconciled: null` and no note; an item filed after `as_of` is not read; a derived Q4 reconciles with derived items and their four values, and with an item missing in one part says `q4_item_missing`; the roles on Caterpillar's and Coca-Cola's real figures and on the mis-signed Q2 2025; Hypothesis: a match always closes within its allowance.

Exit: on the eight companies, last five years as of 2026-11-30, every axis that does not add up carries one of the two codes; Coca-Cola and P&G reconcile in every period, Caterpillar wherever its segments are read; Walmart and Exxon do not, each with its reason.

**Step 3. Results on the eight companies, review notes, docs.**

## Alternatives considered

- **A share threshold in the engine (a gap over a tenth is "does not reconcile").** It moves the app's display rule into the engine without a reason from accounting. The filing's own reconciling items are evidence; the share is given so the app can still show size.
- **Make the reconciling items members of the split.** Then every segment axis would "add up", and a student would see "Corporate" as a segment. ASC 280 keeps them apart, and so does the app's chart: they stay a separate list.
- **Exxon's segment × region pairs (the rest of item 6).** A segment's revenue would be the sum of its US and non-US pairs, only when both are filed. It needs a rule for which pairs complete a member (Johnson & Johnson's franchises sit on other pairs, 275 rows left out). Left in #680 item 6 for a later item; Exxon keeps `split_not_reconciled`, which is true.
- **Prefer `OperatingSegments` (gross) and subtract the elimination pair.** The same number when all three are filed, but two figures and their rounding where the filing gives one.

## Files to change

- `domains/fundamentals/revenue_parts.py`: `shown_axis`, `_filing_view` (forms order, items), `AxisView.items`, `_subtract` (derived items), `_axis_dict` (match, fields, notes), module docstring rules 1 and 9; `ITEM_ROLES`, `UNRECONCILED_REASONS`.
- `tests/fundamentals/test_revenue_parts.py`: the tests above.
- `docs/team-sync.md`, `docs/versions.md`, `docs/build-plan.md` on merge.

## Product impact

For the brief's Q5 (what does Apple sell, and where) on card B's revenue-parts box (`docs/designs/f2-revenue-parts.md`):

- **Engine need 4 answered.** Every axis that does not add up now says why: `split_reconciled` (the difference is corporate and elimination items the filing itself states, named, with amounts and their filing) or `split_not_reconciled` with a `reason`. A rule the app can use instead of the over-a-tenth one: a split can be drawn, with the gap as its hatched part reaching the filed total ("What a bar is"), unless `reason` is `members_not_read` (Warren does not read this division yet: Exxon, Caterpillar 2021–22). Walmart's 36M gap stays drawn. How the items are shown is the front-end's call; only items with `in_reconciliation` true are part of the gap.
- **Caterpillar's segments change values**: outside sales, not sales including other segments (FY2025: Construction 24,800M, was 25,060M; Resource 12,185M, was 12,474M; Power & Energy 27,143M, unchanged; All Other 46M; the four-segment aggregate is a confirmed subtotal). Each axis says its basis (`outside_sales`); Coca-Cola's and P&G's stay as filed, with eliminations as an item. Changes over the year (v0.10.81) follow.
- **New codes for the catalogue**: `split_reconciled` and `split_not_reconciled` with four reasons; item roles (`ITEM_ROLES`); item names on the eight companies: `CorporateNonSegment`, `ConsolidationEliminations`, `IntersegmentElimination`, `EliminationsAndReconcilingItems`, `CorporateReconcilingItemsAndEliminations`, `MaterialReconcilingItems`. A sentence for `split_not_reconciled` should say Warren did not find the items in the report's data, not that the report does not say (professor 4): "Warren no encontró en los datos del reporte las partidas que expliquen la diferencia".
- **Not covered here** (backlog): the year-earlier `change` (v0.10.81) does not compare reconciling items, and no change code says one year reconciles and the other not.
- **Lesson ideas**: what a reconciling item is (ASC 280), gross against outside sales (Caterpillar, Coca-Cola), why All Other is not a reportable segment (ASC 280-10-50-15), and XBRL tags as the filer's choice (Coca-Cola's `MaterialReconcilingItems` holding the segments' sum).
- Nothing is removed or renamed; no stored number or valuation changes (revenue parts feed no run).

## Results

All eight companies, last five fiscal years, as of 2026-11-30, on the restored snapshot of dec.01.2026 (script outside the repo, `revenue_parts_series`).

| Company | Axes that do not add up | Now |
|---|---|---|
| Caterpillar | 21 segment periods (gap −110% of revenue in 18, +65–70% in 2) | 19 `split_reconciled`, each by `CorporateNonSegment` alone (FY2025 −805M; FY2025 Q2 −192M despite the mis-signed elimination); 2 `split_not_reconciled`, `members_not_read` (FY2022 Q1 and Q4, read from a 2023 filing on a sub-segment axis Warren skips) |
| Coca-Cola | 10 | 10 `split_reconciled` by `ConsolidationEliminations` and `CorporateNonSegment`; `MaterialReconcilingItems` is `segments_sum` in all 10 |
| P&G | 15 | 15 `split_reconciled` by `CorporateNonSegment` (largest difference 2M, within the allowance) |
| Walmart | 11 | 11 `split_not_reconciled`, `no_items_filed` (gaps 5–52M, under 0.01%) |
| Exxon | 4 | 4 `split_not_reconciled`, `members_not_read` (Upstream, Energy, Chemical and Specialty Products on segment × region pairs) |
| Apple, Microsoft, J&J | none | unchanged |

Item roles over the 75 periods: 19 `netted_in_outside_sales` and 15 `sum_of_items` (Caterpillar), 10 `segments_sum` (Coca-Cola).

`member_forms_disagree`, now independent of row order: Exxon's product axis has it on 3 members in 12 periods, where it had 1 (`SalesAndOtherOperatingRevenue`); the two added (`OtherRevenue` 3,269M one-axis against 2,054M on the segments' pair in FY2025; `IncomeFromEquityAffiliates`) were missed only because of the order rows were stored in. Caterpillar keeps its one (FY2022 Q1 `OtherSegments`). No other company changes.

## Review notes

(Design review, dec.02.2026. Each reviewer saw only this doc and the code.)

- **Explainer**, 13 guesses, all answered in the plan: where outside-sales pairs enter (`shown_axis`), the order of forms, when `member_forms_disagree` fires, how items are read, the allowance, derived items, field names, product axes (any axis that does not add up gets a code), the subtotal rule's role in the gap, the Exxon reason. Taken.
- **Analyst**, NOT READY, three blockers, all fixed: (1) the largest set picked nonsense items when one item is the sum of others (Caterpillar Q2 2025, mis-signed elimination): item roles, and a total must be the largest; (2) segment sums and overlapping items listed as reconciling items: roles; (3) Caterpillar 2021–22 on a sub-segment axis: the exit says so, and the reason is `members_not_read`. Smaller, taken: All Other's gross less its elimination pair agrees; Walmart's bar (the app rule above). Noted, backlog: Exxon files the segments' gross sum, intersegment and corporate one-axis, a later item could reconcile it; J&J's `OperatingSegments;Geographical=US` may be gross.
- **Professor**, GO: citations right; take the basis per axis (`outside_sales`), All Other is not a reportable segment (lesson), the whole set first (it already is; now stated), the Spanish sentence on what Warren found, not what the report says. XBRL US DQC_0150 checks that `ConsolidationItemsAxis` members add up to the total, the same tie-out as Step 2.3.
- **Front-end lead**: 8 points. Taken: a reason, so the app needs no share rule (1, 2); `members_sum` (3); items' filings and derived values (4); `q4_item_missing` (5); wording of the display (7); item names listed (8). Backlog: the year-earlier change of items (6).
