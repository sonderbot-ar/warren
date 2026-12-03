# Backlog #703 item 9: the year-earlier change of reconciling items

Issue: https://github.com/sonderbot-ar/warren/issues/703 (item 9, front-end lead 6 on the #680 item 6 design review; engine need 4 in `docs/designs/f2-revenue-parts.md` on the front-end branch) · Branch `backlog-703-item-changes` · Version v0.10.85 when merged.

Status: Done (dec.03.2026). Merged as v0.10.85 (PR #707, merge `754dec8`); gatekeeper GO; CI green. Gatekeeper note for later: `previous_item_differs` is not checked when the first filing has no item of that name (name-only matching, stated as a limit; #708 item 4).

## Problem

Since v0.10.81 every axis of `revenue_parts` and `revenue_parts_series` carries a `change` against the same fiscal period a year earlier, and every member its own `change` (amount, growth, contribution, share of the total's change). Since v0.10.83 a segment axis that does not add up lists the filing's own reconciling items (`reconciling_items`: corporate, eliminations; ASC 280-10-50-30) and says whether they close the gap (`reconciled`, `split_reconciled` or `split_not_reconciled`).

The two do not meet. Card C (#698) will name the part that moved revenue most. On Coca-Cola or Caterpillar segments, part of a year's revenue change is a change in the eliminations or the corporate item, not in any segment, and today the app cannot say how much: the items have no year-earlier value, and the axis change has no year-earlier gap. Nor does any change code say that one year's gap is explained by the filing's items and the other year's is not, so a student could read a gap change as if both sides were on the same footing.

## Plan

**Step 0. This doc** and its review (explainer, analyst, professor; the front-end lead on Product impact).

**Step 1. The items' change** (`domains/fundamentals/revenue_parts.py`, `add_changes` and `_with_changes`; tests in `tests/fundamentals/test_revenue_parts.py`).

1. Each entry of an axis's `reconciling_items` gains `change`: `null` when the year-earlier axis files no item of that name (or there is no year-earlier axis), else `{previous_value, amount, previous_in_reconciliation, previous_role, notes}`. The year earlier is the same reading the members' change uses: the comparative column of the filing that gives this split as shown (`same_filing` true), else the year-earlier period's own reading. `previous_in_reconciliation` and `previous_role` are the year earlier's `in_reconciliation` and `role`. `amount` is `financial_math.difference(value, previous_value)`, and is `null` when any of these holds (analyst 1 and 2):
   - a recast lies between the two splits (`previous_basis_differs`), the same gate as a member's change;
   - the item's `role` is not `reconciling` in either year (a sum of the segments, a sum of other items, or an elimination already netted out of outside-sales members): its change is money already in the members, so card C would count it twice. Item note `item_not_reconciling` `{role, previous_role}`;
   - the year earlier comes from a later filing's comparative column and the year earlier's first filing on the axis gave the item another value, beyond the two sides' rounding (a later filing can recast or re-sign an item: Caterpillar's Q2 2026 10-Q gives Q2 2025's eliminations as +1,479M, its own 10-Q −1,497M). Item note `previous_item_differs` `{previous_value, own_value, allowed}`.
   The two item note codes are `ITEM_CHANGE_NOTE_CODES`. Items are matched by name only, with no rename map: a relabelled item reads as removed and added (analyst 3; Step 2 finds one, on sum items only). No growth, contribution or share: eliminations are negative, so a growth rate over them misleads (Damodaran, growth over a negative base), and an item is not part of the split whose shares add to one. Items are listed on every axis that has them; today only segment axes do.
2. The axis `change` gains `previous_gap` (the year earlier's `gap`: 0 when it adds up, `null` when it had no total), `gap_change` (`difference(gap, previous_gap)` when both are known, the basis gate passes and no member was added or removed: a member that became an item moves the gap with no money moving, analyst 4; else `null`), `previous_reconciled` (the year earlier's `reconciled`) and `removed_items` (`[{item, previous_value}]`, the year earlier's items not filed now, largest first by size, as `reconciling_items`, whatever their role). On an axis with no year earlier (`no_previous_axis`, `no_previous_period`) these are `null`, `null`, `null`, `[]`, and each item's `change` is `null`. A derived current quarter gets item changes like any axis, against the year earlier's own reading (a derived quarter never has a comparative column).
3. A new change note, `reconciled_in_one_year`, on the axis change when both sides have a total that the split does not add up to and exactly one reconciles (`reconciled` true on one side, false on the other): params `reconciled`, `previous_reconciled` (booleans), and `reason`, copied from the `split_not_reconciled` note of the side that does not reconcile. It is added to `CHANGE_NOTE_CODES`. When one side adds up and the other does not, `split_not_in_both` already says so, and `reconciled` is `null` on the side that adds up, so no new note.
4. Nothing else changes: member changes, shares, `parts_add_up` (still true only when both splits add up) and every existing note are untouched.

Tests: a Coca-Cola-like axis in two years, items matched with their amounts and `previous_in_reconciliation`, and the bridge (professor 4): when both years reconcile with the same items and the members do not change set, the members' amounts plus the items' amounts equal the total's change; a Caterpillar-like axis where only the corporate item gets an amount; a comparative item whose first filing gave another sign gets `previous_item_differs` and no amount; a member that became an item gives no `gap_change`; an item filed only a year earlier goes to `removed_items` and one filed only now has `change` null; `gap_change` equals the gap difference; a recast between the two filings gives `previous_value` but `amount` and `gap_change` null; one year reconciled and the other `items_do_not_match` gives `reconciled_in_one_year` with that reason, in both directions; both reconciled, or one adding up, give no such note; an axis with no year earlier has the four new fields empty; the change code catalogue lists the new code.

Exit: all tests pass, lint clean; no existing field changes value on any test.

**Step 2. Results on the eight companies.** `revenue_parts_series` on the eight companies (Apple, Microsoft, Walmart, P&G, Coca-Cola, Exxon, J&J, Caterpillar), last five fiscal years, as of 2026-11-30, on the restored snapshot, `main` against this branch: every existing field identical, and a count of axes with item changes and with `reconciled_in_one_year`; Coca-Cola's dropped items and P&G's items listed (analyst 5, 6). Exit: no existing field differs; the new note's cases listed and each explained.

## Alternatives considered

- **Growth and share for items too.** A growth rate over a negative base (eliminations) is meaningless, and shares of the total's change are defined over the split's members so that they add to one; giving items a share would break that or need a second sum. The amount is what card C needs ("eliminations took 40M off the change").
- **Fold items into `parts_add_up`.** Would change a v0.10.81 contract the app already reads, for a gain only on axes that do not add up. Left as is.
- **A note for any change in the item set.** `removed_items` and a `null` change say it; a note would fire on most Coca-Cola years (its eliminations moved from a member to an item in fiscal 2025) and add noise.

## Files to change

- `domains/fundamentals/revenue_parts.py`: `add_changes`, `_with_changes`, new `_items_change`, `_item_change`, `_first_items`, `ITEM_CHANGE_NOTE_CODES`, `CHANGE_NOTE_CODES`, module docstring rule 9. `_axis_dict` is unchanged: item `change` is set after it, as a member's is.
- `tests/fundamentals/test_revenue_parts.py`.
- On merge: `docs/versions.md`, `docs/team-sync.md`, this doc's status; #703 closed (items 6–8 moved to a new backlog issue).

## Product impact

Brief Q5, card C (#698, "which part moved revenue most"), and card B's *Ver las cifras* gap row:

- **Adds** `change` on every `reconciling_items` entry (`previous_value`, `amount`, `previous_in_reconciliation`, or `null`), and on every axis change `previous_gap`, `gap_change`, `previous_reconciled`, `removed_items`. With them card C can say how much of the total's change sat in the corporate item and the eliminations, and the gap row can show last year's item beside this year's.
- **One new change code**, `reconciled_in_one_year` `{reconciled, previous_reconciled, reason}`. Two item note codes, `item_not_reconciling` and `previous_item_differs`, say why an item has no amount. Suggested Spanish (professor 6; `{reason}` translated by the app, never shown as a code), with the years swapped by `reconciled`: "Este año las partidas de conciliación del reporte explican la brecha entre la suma de los segmentos y el total; el año anterior no ({motivo}). Compara el cambio de esa brecha con cuidado." For `item_not_reconciling`: "Esta partida repite montos que ya están en los segmentos, así que su cambio no se suma aparte." For `previous_item_differs`: "Un reporte posterior cambió la cifra del año anterior de esta partida ({own_value} a {previous_value}); Warren no calcula su cambio." A dropped item (`removed_items`) is a line the company stopped reporting, not money that disappeared. Lesson: cite IFRS 8 párr. 28 beside ASC 280-10-50-30 (professor 7).
- Nothing renamed or removed; no existing value changes; no stored run or valuation changes.

## Results

All eight companies, last five fiscal years (quarters, years and derived fourth quarters), as of 2026-11-30, on the restored snapshot of dec.01.2026, `main` against this branch (script outside the repo):

- **Every existing field identical** on every axis of every period, once the new fields are set aside.
- **Item changes**: Caterpillar 40 (11 with an amount; 24 `item_not_reconciling`, its sum and netted eliminations; 4 `previous_item_differs`, its 2026 filings restated 2025's eliminations, including the sign flip the analyst named), Coca-Cola 15 (10 with an amount; 5 `item_not_reconciling`, its `MaterialReconcilingItems` segment sum), P&G 10 (8 with an amount; 1 `previous_item_differs`: FY2027 Q1's 10-Q gives last year's corporate item as 165M, the year earlier's own 10-Q 242M). So P&G's segments do carry items (analyst 6): corporate, on 15 axes.
- **`reconciled_in_one_year`** on 4 Caterpillar quarters (FY2022 Q2, Q3; FY2023 Q1, Q4), each against a year-earlier quarter whose segments read `members_not_read` (the 2021–22 sub-segment axis, #703 item 8). No other company.
- **`removed_items`** on 4 Caterpillar periods: `CorporateReconcilingItemsAndEliminations` relabelled `EliminationsAndReconcilingItems`, the one rename by name-only matching misses (analyst 3, professor 5); both are sums of other items, so no amount is lost. Coca-Cola: no removed items within the five years as of 2026-11-30.
- **`gap_change`** given on 36 axes with a non-zero gap.

## Review notes

(Design review, dec.03.2026. Each reviewer saw only this doc and the code.)

- **Explainer**, 13 guesses. Answered in the plan: which year earlier (the members'), `previous_in_reconciliation` defined, items on every axis that has them, the same basis gate, derived quarters, a gap of 0 on an axis that adds up, the reason copied from the other side, `parts_add_up` unchanged, the eight companies named, where item `change` is set. Tag switches: a pair is one tag already (`_comparative`).
- **Analyst**, NOT READY, two blockers, both taken: (1) an amount only for items `reconciling` in both years, with `item_not_reconciling`, and a Caterpillar test; (2) a comparative item checked against the year earlier's first filing, with `previous_item_differs` (fires on Caterpillar 2026 and P&G FY2027 Q1). Also taken: (3) name-only matching stated as a limit, measured in Step 2; (4) no `gap_change` when members changed; (5) and (6) answered in Results.
- **Professor**, GO. Taken: the bridge identity test (4), Step 2 evidence for name-only matching (5), the Spanish sentence (6) and IFRS 8 párr. 28 for the lesson (7).
- **Front-end lead**: the changes for the app are listed in Product impact and in `docs/team-sync.md`; card C (#698) is the consumer.
