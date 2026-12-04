# Backlog #708 item 1: Exxon's segments from their US and NonUs halves

Issue: https://github.com/sonderbot-ar/warren/issues/708 (items 6–8 of #703, from the analyst on PR #702) · Branch `backlog-708-exxon-segments` · Version v0.10.90 when merged.

Status: Done (dec.04.2026). Merged as v0.10.90 (PR #721, merge `970c485`); gatekeeper GO on the second pass; CI green. Follow-ups #722; #708 items 2–4 stay open.

## Problem

Exxon files its revenue by segment (Upstream, Energy Products, Chemical Products, Specialty Products) only as segment × region pairs: `BusinessSegments=Upstream;Geographical=US` and `BusinessSegments=Upstream;Geographical=NonUs`, never one-axis. Warren's rule 1 (`domains/fundamentals/revenue_parts.py`) reads a two-axis row only when its other axis is `ConsolidationItems=OperatingSegments` (or its outside-sales form), so every such pair is left out. As of 2026-10-30 that means, over the last nine years:

- 8 periods (fiscal years 2018–2021, and Q1, Q2 of 2022 and 2023) show only a "Corporate and Financing" line and say `split_not_reconciled` with reason `members_not_read`;
- 14 periods (fiscal years 2022 to 2025, every quarter of 2024 and 2025 and Q1, Q2 of 2026) have no segment axis at all, though each filing gives the four segments.

A student asking how Exxon makes its money (brief Q2 and Q10, the revenue-parts box beside card B) gets products only, not the segments Exxon manages and reports on. The other seven companies file their segments one-axis (or on the `OperatingSegments` pair) and are not affected.

## The rule

The srt taxonomy's `NonUsMember` is "all countries except the United States", so `US` and `NonUs` together are the whole world by definition. A segment filed in one filing, on one tag, exactly once as `US` and once as `NonUs` (and in no other form on that tag) is read as their sum. Nothing is assumed about any other set of regions: Walmart's International (Canada, China, Mexico and Central America, Other) is never summed, since only the filing can say whether its list is complete.

## Plan

**Step 0. This doc.**

**Step 1. Read a segment as the sum of its halves** (`domains/fundamentals/revenue_parts.py`, `tests/fundamentals/test_revenue_parts.py`).

- `REGION_HALVES = ("NonUs", "US")`; `region_half(text)` gives `(axis, member, region)` for a two-axis row whose axes are a segment axis (`BusinessSegments`) and `Geographical` with a member in `REGION_HALVES`, else `None`. Product and region axes are not completed: ASC 280's segment note is where these pairs occur, and a product × region pair on the US alone (Coca-Cola's) is a different table.
- `_halves(rows, axis, accession)`: per tag, the members a filing gives as exactly one `NonUs` row and one `US` row.
- `_filing_view`: a member with no other form on the tag (one-axis, outside-sales pair, `OperatingSegments` pair) gets a fourth form, `SUMMED_FORM` (3), read last: a row with the two values added, the coarser of their two precisions, on their filing. Its halves are kept on `AxisView.summed`. The tag with the most members is still the split's tag (rule 3), now counting summed members.
- `_filings_on_axis`: a filing that gives a segment only as both halves reports on the axis, so it can be the newest filing (rule 2) and enters a part's history (renames, recasts, Q4 presentations).
- `_left_out`: halves that were read are no longer listed as left out; halves not read (a one-axis member won, a missing half) still are.
- Output, added (nothing renamed or removed):
  - every member: `summed_from`, `null` or `[{axis: "Geographical", member: "NonUs", value, decimals}, {… "US" …}]`;
  - every part of a derived Q4 member's `derived_from`: the same `summed_from` for that part;
  - every axis: `members_include_intersegment` (below).
- Unchanged: the split search, the subtotal rule, reconciling items and their roles. Exxon's gross segments sum to its `ConsolidationItems=OperatingSegments` row, which is a segments' sum and not an item (rule 9); the filing's own `IntersegmentElimination` and `CorporateNonSegment` items close the gap, so its axes say `split_reconciled`.

Tests: the Exxon-like filing (four halves, elimination, corporate, the gross sum) reads two segments with their halves and reconciles; a missing half, a region other than US or NonUs, or halves on two tags are not summed and keep `members_not_read`; a one-axis member wins over its halves and the halves stay in `left_out`; a filing with only halves is the newest filing on the axis, point in time; a derived Q4 from halves names each part's halves; `region_half` on edge rows.

Exit: tests green; `ruff check .`, `ruff format --check .`.

**Step 2. Segments gross of sales to one another, against segments net of them** (same files).

Reading the halves exposes a basis change inside Exxon's own filings. Its 10-Ks for 2018–2021 and its 10-Qs of 2022–2023 gave the halves as sales to outside customers (on the revenue-from-customers tag; they add up to revenue with Corporate and Financing). Its filings from 2025 on (the FY2024 10-K, 0000034088-25-000010, first) give them gross of sales to other segments (Upstream sells crude to Energy Products) and with equity-affiliate and other income, on `Revenues`, with the elimination as a separate item; fiscal 2022 and 2023 are gross only as comparative years in those filings. Its 10-Ks and 10-Qs filed in 2023 and 2024 give no halves at all, so as of a date in 2023 or 2024 Exxon has no gross split (analyst). Compared year on year as filed, Upstream would "grow" 187% from Q1 2023 to Q1 2024 and 494% from 2021 to 2022. No recast is seen between the two, because no single period is filed both ways.

- Every segment axis gets `members_include_intersegment`: `true` when the filing's own elimination item (a reconciling item whose filed name holds "Elimination", case as filed: the standard `IntersegmentElimination` and Coca-Cola's custom `ConsolidationEliminations` alike) is among those that close the gap (`split_reconciled`, within its stated rounding), or the split adds up with an elimination filed as a member (Coca-Cola's `Eliminations`); `false` when the members are outside sales (`outside_sales`) or add up with no elimination among them; `null` when it cannot be told, and on product and region axes.
- In `add_changes`, when both years are `true` or `false` and differ (a `null` year gives no note), a change note `intersegment_basis_differs` `{gross: "current" | "previous"}` is added and no part's change is given (`amount`, `growth`, `contribution`, `share_of_change` null, as for `previous_basis_differs`); the totals are still compared. The gap change and item amounts are withheld too (the same `basis_ok`).

- A derived Q4 is not subtracted when its four parts disagree on carrying an elimination item: code `q4_intersegment_differs` (analyst; no real period has it today, since Exxon's net quarters sit on another tag and already stop at `q4_tags_differ`).

Tests: net against gross both ways gives the note and no part changes; net against net gives none; a year that adds up with an `Eliminations` member is gross (Coca-Cola-like); the existing one-year-adding-up test now also expects the note and no gap change.

Exit: tests green (pytest, `ruff check .`, `ruff format --check .`); on real data, with the two new fields set aside, only Exxon's output changes.

**Step 3. Results on the eight companies.** On the restored snapshot (`warren-20261201T104217Z`), `main` against this branch, as of 2026-10-30: `revenue-parts show --years 9 --json` for every company, compared with the two new fields removed. Exit: only Exxon differs.

## Results (dec.04.2026)

- **Seven companies:** byte for byte the same apart from the two new fields. `summed_from` is filled nowhere outside Exxon. `members_include_intersegment` is `true` on Coca-Cola's 40 segment periods (its `Eliminations` member or item), `false` or `null` elsewhere; no `intersegment_basis_differs` note outside Exxon.
- **Exxon, 22 periods change:**
  - 8 periods that said `members_not_read` now add up to the total: fiscal years 2018–2021 (Downstream, Chemical, Upstream, Corporate and Financing) and Q1, Q2 of 2022 and 2023 (four segments and Corporate and Financing), all as sales to outside customers.
  - 14 periods that had no segment axis now have one, all `split_reconciled` by the filing's own `IntersegmentElimination` and `CorporateNonSegment`: fiscal years 2022–2025, the four quarters of 2024 and of 2025 (Q4 derived), Q1 and Q2 of 2026. FY2025: Upstream 107,151M (55,662 + 51,489), Energy Products 291,616M, Chemical Products 32,982M, Specialty Products 20,460M; their sum 452,209M equals the filing's own `OperatingSegments` row; less 121,005M of eliminations plus 1,034M corporate gives revenue, 332,238M (analyst, checked against 10-K 0000034088-26-000045).
  - 3 comparisons now carry `intersegment_basis_differs` and no part's change: FY2022 against FY2021 (Upstream would have read +494%), Q1 2024 against Q1 2023 (+187%) and Q2 2024 against Q2 2023.
- The Q4 guard changes no real output.
- Tests: 3,376 pass, 10 skipped; ruff clean.

## Design review (dec.04.2026)

- **Explainer** (23 guesses). Taken: where the gross halves first appear, what "elimination" matches, the `null` case of the change note, the exit criteria (pytest too; new fields set aside), the snapshot used. Not restated here: rules 1–9 and the Q4 derivation are the module docstring's (`domains/fundamentals/revenue_parts.py`), which every revenue-parts design doc cites by number.
- **Analyst: READY**, no blockers. Figures checked against the FY2025 10-K; the flag right on all eight companies; the three notes all gross against net. Taken: the "since fiscal 2022" wording (the halves first appear in the 10-K filed in 2025); gross segments also hold equity-affiliate and other income (the Spanish now says so); a Q4 guard and its test (`q4_intersegment_differs`). Left open: the flattened 10-Q members and the missing Q3 2023 split (below); `null` against `false` gives no note (a `null` year does not reconcile anyway).
- **Professor: SOUND.** US + NonUs is a partition by the srt definitions; ASC 280-10-50-22(a)–(b) and 50-30 make gross and outside-customer revenue different measures. Taken: a test that a custom "US and Canada" member is not a half (the rule accepts only the member `US`; other dimensions are excluded since a half must be a two-axis row). Not taken: matching the standard `IntersegmentElimination` member exactly before the substring. Coca-Cola's elimination is the custom `ConsolidationEliminations` and its member `Eliminations`, so the exact name alone would call its gross years net and withhold correct comparisons; on a segment axis every elimination item is between segments. Filed as an idea: compare on outside-customer sales when a gross filing also tags them (ASC 280-10-50-22(a)).
- **Product lead: CHANGES NEEDED, all taken.** The brief questions are Q5 and Q3 (the revenue-parts box in card B, `docs/designs/f2-input-charts.md`), and Q14 (Exxon and OPEC); the app matches halves by `member`, never by position; the Spanish replaced with the lead's (below).


## Alternatives considered

- **Sum any complete-looking set of regions.** Walmart's International segment lists Canada, China, Mexico and Central America, and Other; whether "Other" closes the set is not in the data. Only US and NonUs are a partition by their definitions. Rejected.
- **Check the summed segments against the filing's `OperatingSegments` one-axis row before reading them.** Exxon files it in its 10-Ks since 2022 (452,209M for 2025, equal to the four segments' halves) but not in its older filings or 10-Qs, so it cannot be a condition. The existing rules already use it: it is a segments' sum, never a reconciling item.
- **Read the halves as a second, region axis for each segment.** A student's question is "which business", and the region split is already on the region axis (product × region pairs). Not now.
- **Infer gross or net from the size of the gap alone.** A gap can be corporate items, rounding or unread members; only the filing's own elimination says the members are gross. Rejected.
- **Exxon's flattened custom members (`EnergyProductsNonUS`, `UpstreamUnitedStates`, in its 10-Qs of 2018–2022).** Each is one-axis, so it is read as filed, as today; joining them into segments would need the member names to be parsed. Left as filed; noted below.

## Files to change

- `domains/fundamentals/revenue_parts.py`: `REGION_HALVES`, `region_half`, `_halves`, `_sum_of_halves`, `SUMMED_FORM`, `_filing_view`, `_filings_on_axis`, `AxisView.summed`, `_summed_from`, `_member_parts`, `_axis_dict`, `_include_intersegment`, `_left_out`, `_period_dict`, `add_changes`, `CHANGE_NOTE_CODES`; module docstring rule 1.
- `tests/fundamentals/test_revenue_parts.py`.
- `docs/designs/backlog-708-exxon-segments.md` (this doc); on merge `docs/versions.md`, `docs/team-sync.md`.

## Product impact

Brief Q5, and Q3 through the DCF's cells: the revenue-parts box in card B (`revenue_seed`, `docs/designs/f2-input-charts.md`, Step 0 and Engine needs #472). Q14 (Exxon and OPEC) gains too, since Upstream becomes visible.

- **Exxon gets a segment split** in 22 more periods of the last nine years: Upstream, Energy Products, Chemical Products, Specialty Products (Downstream and Chemical before 2022). The empty, labelled bar for Exxon's segments can now be drawn.
- **Added fields, nothing renamed or removed:**
  - `members[].summed_from` (and in each part of a derived Q4's `derived_from`): `null`, or the two halves `{axis, member ("NonUs" then "US"), value, decimals}`; the app matches them by `member`, never by position. For *Fuente*: the figure is the sum of two filed figures. Spanish (product lead): "{empresa} no reporta los ingresos de {segmento} en una sola cifra: los da separados para Estados Unidos (US$ {us} millones) y el resto del mundo (US$ {non_us} millones). Warren suma las dos, que vienen del mismo reporte. [Ver reporte]"
  - `members_include_intersegment` on every axis (`true`, `false` or `null`; always `null` on product and region axes). When `true`, the bar's parts add to more than revenue by the sales between segments; the hatched gap (the filing's elimination and corporate items, `split_reconciled`) is how the app already draws that. Spanish under the bar (product lead, with the analyst's point that gross segments also hold equity-affiliate and other income): "Cada segmento incluye lo que vende a otros segmentos de {empresa} (por ejemplo, el crudo que Upstream, exploración y producción, vende a Energy Products, refinación y combustibles), además de otros ingresos. Por eso los segmentos suman más que el ingreso total; la franja rayada muestra esas ventas internas, que se descuentan, junto con las partidas corporativas."
- **New change note** `intersegment_basis_differs` `{gross: "current" | "previous"}` (in `CHANGE_NOTE_CODES`): no part's change is shown, like `previous_basis_differs`. Spanish (product lead, with the professor's why): "En {periodo} los segmentos incluyen sus ventas a otros segmentos y en {periodo_anterior} no (or the reverse, per `gross`). Como miden cosas distintas, Warren no calcula el cambio de cada segmento: compararlos inflaría el crecimiento. El ingreso total sí se compara." On today's data: Exxon FY2022 against FY2021, and Q1, Q2 2024 against Q1, Q2 2023. Card C (#698) must not name a part that moved revenue most when this note is present.
- **New Q4 code** `q4_intersegment_differs` (a period note, like `q4_members_differ`): no derived fourth quarter on that axis. None on today's data.
- No other company's output changes, apart from the two new fields (`summed_from` null; `members_include_intersegment` as computed).

## Gatekeeper (PR #721)

- **First pass, NO-GO, one blocker, fixed:** `_halves` paired a filing's halves across all its periods, so on a whole company's rows (a filing repeats last year's halves as comparatives) nothing paired, and a halves-only filing never counted as the newest filing on the axis. Exxon's derived Q4s of 2024 and 2025 said `presentation.members_match_newest` false; it is true. Halves are now paired within one period (the newest complete one kept), with a test that fails on the first version. Only those two Exxon Q4 presentations change (and FY2025Q4's view of its year-earlier presentation). Pairs that share a period end (a 10-Q's quarter and year to date) are ordered by length too, so the pick never depends on row order. Ideas filed in the follow-up issue: `_filing_view` on several periods' rows keeps the last row read (older behaviour); a test that a non-segment "Elimination" name cannot flip the flag; say in team-sync that `null` against `false` gives no note; outside-customer comparisons; Exxon's flattened 10-Q members.

## Not done here (rest of #708)

- Item 2 (J&J's `ConsolidationItems=OperatingSegments;Geographical=US`), item 3 (Caterpillar 2021–22's sub-segment axis) and item 4 (renamed reconciling items) stay open in #708.
- Exxon's flattened custom members (2018–2022 10-Qs) are read as filed, so those quarters show eight region-segment parts while the years show four segments; a year-on-year change across the two says `members_change`.
