# Backlog #703 items 1–5: reconciling items, hardened

Issue: https://github.com/sonderbot-ar/warren/issues/703 (gatekeeper notes 1–4 and 6 on PR #702, backlog #680 item 6, `docs/designs/backlog-680-reconciling-items.md`) · Branch `backlog-703-reconciling-hardening` · Version v0.10.84 when merged.

Status: Done (dec.03.2026). Merged as v0.10.84 (PR #705, merge `3585895`); gatekeeper GO; CI green. Gatekeeper notes for later: the twelve-item test could assert the expected code, not only that the reason is not `too_many_items`; a large axis with unread pairs reports only `too_many_members`; `gap_within_rounding` counts the members and the total, not items, since no item set matched.

## Problem

v0.10.83 checks a segment axis that does not add up against the filing's own reconciling items (ASC 280-10-50-30) and gives every such axis `split_reconciled` or `split_not_reconciled` with a reason. The gatekeeper gave GO with five notes that change no result on the eight companies today but leave edges where the output is wrong or missing:

1. **A derived fourth quarter's allowance.** `reconcile` allows half a rounding unit per figure. A derived member or item is FY − Q1 − Q2 − Q3, four rounded figures, so it can be off by four half-units; the derived-total check in `_axis_dict` already allows four. A derived quarter whose items match within that wider band reads `items_do_not_match` today.
2. **An axis over `MAX_MEMBERS` (20).** The split search is skipped (`too_many_members` note), and so is the reconciliation: the axis gets neither `split_reconciled` nor `split_not_reconciled`, which breaks the v0.10.83 promise that every axis that does not add up gets one of the two.
3. **Item order.** `reconciling_items` is sorted by signed value, highest first, so a large elimination (negative) comes last, after a small corporate item. A list read top-down should start with what moves the gap most.
4. **`unread_members` on other tags.** The member names Warren skips are collected from every tag in the filing. A pair on another revenue tag (not the split's) can make the reason `members_not_read` when the split's own tag is fully read and the real reason is `items_do_not_match`.
5. **No cap on items.** `reconcile` tries every subset of items and `item_roles` runs a subset search per item, so cost grows as n·2ⁿ. Members are capped at 20; items are not.

Items 6–9 of #703 (Exxon's and J&J's pairs, Caterpillar 2021–22's sub-segment axis, the year-earlier change of items) stay in #703.

## Plan

**Step 0. This doc.**

**Step 1. The five fixes** (`domains/fundamentals/revenue_parts.py`, `tests/fundamentals/test_revenue_parts.py`).

1. `reconcile(gap, items, counted, decimals, per_figure=1)`: the allowance is `split_tolerance(counted + size, decimals) × per_figure`, so every figure (members counted, items in the set, the total) gets four half-units. `_axis_dict` passes `per_figure=4` (`DERIVED_PER_FIGURE`) for a derived axis, the same factor the derived-total check uses (`within`). The roles (`item_roles`) and the split search (`find_split`) keep one half-unit: widening the roles would make a chance `segments_sum` or `sum_of_items` likelier and take items out of the match. Both split notes gain `allowance_per_figure` (the band for one figure: half a unit, or two units when derived); `split_reconciled` also gains `allowance`, the whole band the matched set was allowed to miss by (a band, not the actual miss, which is `gap` minus the items). This is a worst-case bound, looser than XBRL Calculations 1.1's round-to-nearest check, never stricter (professor 1).
   - **A derived gap that is only rounding** (analyst 2): the split search allows one half-unit per figure, so a derived axis that adds up within four but not one reaches the match with a gap that is rounding, and `reconcile` never tries the empty set. Such an axis gets the reason `gap_within_rounding` (after `members_not_read`) when no item set matches.
2. An axis with a total and more than `MAX_MEMBERS` members gets `split_not_reconciled` with the new reason `too_many_members` and `reconciled: false` (it was `null`); no match is tried (the gap still counts every member, as today). The existing `too_many_members` axis note stays. It is the first reason in `UNRECONCILED_REASONS`, since nothing was searched.
3. `reconciling_items` is sorted by size (absolute value), largest first, ties by name. The `split_reconciled` note's `items` keep name order (the match's order), as today.
4. `unread_members` counts only rows on the split's tag (`AxisView.tag`), in `_filing_view`. A derived quarter keeps the union of its four parts' lists, each now on its own split's tag.
5. `MAX_ITEMS = 12`: an axis with more filed items than that (all of `reconciling_items`, before roles; a derived quarter counts its derived items) is not matched and not given roles (each item's `role` is `null`); it gets `split_not_reconciled` with the new reason `too_many_items`. 12 items is 12 × 2¹¹ ≈ 25,000 subset sums for the roles, the cost of a 15-member split search. The most items on one axis on the eight companies is checked in Step 2.

Reasons, most specific first: `too_many_members`, `members_not_read`, `gap_within_rounding`, `q4_item_missing`, `too_many_items`, `items_do_not_match`, `no_items_filed`.

Tests: a derived Q4 whose items match only within four half-units per figure reconciles, and one dollar past that does not; `reconcile` with `per_figure` at its edge; 21 members with a total get `split_not_reconciled`/`too_many_members`; items listed largest first by size (the Caterpillar-like test's order changes on purpose); an unread pair on another tag does not make `members_not_read`, one on the split's tag still does; 13 items get `too_many_items` with roles `null`, 12 are still given roles; a derived gap inside four roundings says `gap_within_rounding`.

Exit: all tests pass; every axis with a total that does not add up carries one of the two codes, whatever its size.

**Step 2. Results on the eight companies, review, docs.** Run `revenue_parts_series` on the eight companies (Apple, Microsoft, Walmart, P&G, Coca-Cola, Exxon, J&J, Caterpillar), last five fiscal years, quarters and years, derived fourth quarters included, as of 2026-11-30, before and after; every difference explained. Expected: no code changes (the issue says none of the five fires today), only the order of `reconciling_items` and the new params. Exit (analyst 5): Exxon's four periods stay `members_not_read`.

## Alternatives considered

- **Widen the roles' band for a derived quarter too.** Consistent, but the roles decide what is left *out* of the match; a wider band there makes more items look like sums by chance. The issue is about the match only.
- **A split search over 20 members by a smarter algorithm (meet in the middle).** Nothing on the eight companies comes near 20 members (the most is checked in Step 2); a code is enough until a company needs it.
- **Order items by role, then size.** The role is already a field; the app can group by it. Size alone keeps one rule.

## Files to change

- `domains/fundamentals/revenue_parts.py`: `reconcile`, `_filing_view` (`unread_members`), `_axis_dict` (allowance, reasons, order, cap), `UNRECONCILED_REASONS`, `MAX_ITEMS`, module docstring rule 9.
- `tests/fundamentals/test_revenue_parts.py`.
- `docs/team-sync.md`, `docs/versions.md`, `docs/build-plan.md` (no milestone row; backlog) on merge.

## Product impact

For brief Q5 (card B's revenue-parts box, `docs/designs/f2-revenue-parts.md`, engine need 4):

- **Three new reasons** for `split_not_reconciled`: `too_many_members` (Warren did not search this split: over 20 parts), `too_many_items` (over 12 reconciling items filed) and `gap_within_rounding` (a derived fourth quarter whose difference is inside the rounding of the four figures it comes from). The app's catalogue needs a sentence for each; none fires on the eight companies. Suggested (professor 4: "desglose", not "división", and say the report's figures are unchanged): "Este desglose tiene demasiadas partes para que Warren lo revise; las cifras del reporte no cambian" / "El reporte lista demasiadas partidas de conciliación para que Warren las revise; las cifras del reporte no cambian" / "La diferencia cabe en el redondeo de las cuatro cifras de las que sale este trimestre".
- **New params**: `allowance_per_figure` on both split notes and `allowance` on `split_reconciled`: the rounding band, in the axis's currency. A student label: "margen por redondeo".
- **Order changes**: `reconciling_items` is now largest first by size, not by signed value. An app that showed the list in engine order shows eliminations first.
- **A reason can change** from `members_not_read` to `items_do_not_match` where the unread pairs were on another tag (none on the eight companies, Step 2 checks).
- `role` can be `null` (with `too_many_items` or `too_many_members`). Nothing is removed or renamed; no stored number or valuation changes.

## Results

All eight companies, last five fiscal years (364 axes, quarters, years and derived fourth quarters), as of 2026-11-30, on the restored snapshot of dec.01.2026, `main` against this branch (script outside the repo, `revenue_parts_series`):

- **No reason, code or `reconciled` changes on any axis.** Caterpillar 19 `split_reconciled` and 2 `members_not_read`; Coca-Cola 10 and P&G 15 `split_reconciled`; Walmart 11 `no_items_filed`; **Exxon 4 `members_not_read`, unchanged** (its unread segment × region pairs are on the split's own tag, so the analyst's worry does not apply today); `unread_members` lists identical everywhere.
- **Item order changes on 29 axes**, the ones with eliminations larger than the corporate item (Caterpillar, Coca-Cola).
- **The caps are far away**: at most 12 members and 3 items on one axis.
- **The widest band**: Coca-Cola's derived FY2025 Q4, `allowance` 16M (it reconciled before too, within one half-unit). No derived axis has a gap that is only rounding.

## Review notes

(Design review, dec.03.2026. Each reviewer saw only this doc and the code.)

- **Explainer**, 15 guesses. Answered in the plan: what `per_figure` multiplies (every figure), the allowance for a note with no match (`allowance_per_figure`), band not miss, which notes, what the item cap counts (all filed items) and derived items, the old `too_many_members` note kept, `reconciled` false not null, where `too_many_items` is checked, the eight companies and periods. The docstring's wording is in the code.
- **Analyst**, READY. Taken: the derived gap that is only rounding (`gap_within_rounding`, with a test); the doc says the item cap counts all items; Exxon's four periods as an exit check (held). Agreed: 4× is a hard bound and loose, no chance match on the eight companies; size order; the caps.
- **Professor**, GO. Taken: the bound is looser than Calculations 1.1, stated; the widest band reported (16M); "desglose" and "las cifras del reporte no cambian" in the Spanish; a label for the band. The link to `f2-revenue-parts.md`: that doc is on the front-end branch `f2-revenue-parts`, not yet on `main`. Idea for the app: a lesson card on why revenue is not the sum of the segments.
- **Front-end lead**: not asked separately; the changes for the app are three reason codes, two params and an order, listed in Product impact and in `docs/team-sync.md`.
