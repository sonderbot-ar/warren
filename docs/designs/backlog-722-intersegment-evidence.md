# Backlog #722 items 1, 2 and 5: the newest split from its own period, and which test says a segment is gross

Issue: https://github.com/sonderbot-ar/warren/issues/722 (follow-ups from the review of PR #721, backlog #708 item 1) · Branch `backlog-722-intersegment-signal` · Version v0.10.91 when merged.

Status: Done (dec.04.2026). Merged as v0.10.91 (PR #724, merge `971ebfa`); gatekeeper GO; CI green. Items 3 and 4 stay open on #722. Gatekeeper follow-ups (non-blocking): a test that an axis over the member or item caps gives `null` evidence, and one that a plural `IntersegmentEliminations` falls to the other-name codes.

## Problem

Two gatekeeper and professor notes on PR #721, both in `domains/fundamentals/revenue_parts.py`:

1. **The newest split mixes periods (item 1, gatekeeper).** For a derived fourth quarter, `_period_dict` asks whether its members are the newest filed split's members (`presentation.members_match_newest`). It reads that split with `_filing_view(rows, axis, accession)` over the company's whole history. A filing repeats earlier periods as comparatives (a 10-K's segment note gives three years), and `_filing_view` keeps one row per member and form, whichever period is read last. Only the member *set* is used, so a member filed only for a comparative year (a segment dropped two years ago) joins the newest split's members and `members_match_newest` turns false although the newest period's split is the same. No real period shows it today (Step 3), but it is wrong by construction.
2. **The "Elimination" signal is a substring, and nothing says which test fired (item 2, professor and gatekeeper).** `members_include_intersegment` (v0.10.90) is true when a reconciling item or a member whose filed name holds "Elimination" closes the gap. A name `IntersegmentElimination` (the us-gaap member) names sales between segments, the clearest evidence; any other elimination name (Coca-Cola's `ConsolidationEliminations` item, which may be the standard us-gaap or srt `ConsolidationEliminations` member covering eliminations of any kind, or its `Eliminations` member) is weaker. Names are compared as filed: the FSN text carries no namespace, so Warren cannot tell a standard member from a company's own with the same name. The app and a reviewer cannot tell which one decided, and no test pins that an elimination filed outside the segment axis cannot flip the flag.

Item 5 (analyst): a year whose flag is `null` compared with one whose flag is `false` gives no `intersegment_basis_differs` note. That is deliberate (a `null` year neither reconciles nor adds up, so there is nothing to compare on a basis), and is now said in team-sync for the app.

Items 3 and 4 stay open on #722 (see *Left open*).

## Plan

**Step 0. This doc.**

**Step 1. Read the newest split from its own period** (`revenue_parts.py`, `tests/fundamentals/test_revenue_parts.py`).

- New `_own_period_rows(rows, axis, accession)`: the filing's rows for the newest `(period_end, quarters)` it reports on `axis` (a one-axis or `OperatingSegments` member, or a US/NonUs half); `[]` when it reports none.
- `_period_dict` reads the newest split's members from those rows only.

Test: a 10-K for FY2020 repeats FY2019 unchanged and FY2018 with a segment C that no later year has; Q4 FY2019 is derived from A and B and `members_match_newest` is true (false before the fix, checked); the helper keeps the newest period's rows and returns `[]` on an axis the filing does not report.

Exit: tests green; `ruff check .`, `ruff format --check .`.

**Step 2. Name the test that set `members_include_intersegment`** (same files).

- `_include_intersegment` returns `(flag, evidence, name)`. The tests run in the v0.10.90 order (outside sales; the split adds up; reconciling items close the gap); within each, the name `IntersegmentElimination` is tried before any other name holding "Elimination". Since "Elimination" is a substring of `IntersegmentElimination`, the flag itself is the same on every input:
  1. any member is read from its outside-sales pair (`outside_sales`, as in v0.10.90): `false`, `outside_sales`;
  2. the split adds up: `true`, `intersegment_elimination_member` when a member *in the split* is `IntersegmentElimination`; else `true`, `elimination_member` when one holds "Elimination"; else `false`, `no_elimination`;
  3. the reconciling items that close the gap (those `split_reconciled` lists, role `reconciling` only; a segments' sum, a sum of items or an elimination netted out of outside sales never counts): `true`, `intersegment_elimination_item` when `IntersegmentElimination` is among them; else `true`, `other_elimination_item` when another holds "Elimination" (this includes a line mixing corporate items and eliminations, such as Caterpillar's `CorporateReconcilingItemsAndEliminations`; pinned by a test, and never reached today because Caterpillar's members are outside sales);
  4. otherwise (including an axis over the member or item caps, which is not searched) `null`, `null`, `null`; and the same on product and region axes.
- New constant `INTERSEGMENT_EVIDENCE` lists the six codes.
- Output, added: every axis gets `intersegment_evidence` (one of the six codes, or `null` exactly when the flag is `null`) and `intersegment_evidence_name` (the filed member or item name the code rests on, for the four elimination codes; `null` for `outside_sales`, `no_elimination` and `null`), so the app never repeats the engine's name test. Nothing renamed or removed; no number changes.
- A derived Q4's flag is computed the same way on its derived items (items present in all four parts, as before); `q4_intersegment_differs` is unchanged.

Tests: the Exxon-like filing says `intersegment_elimination_item` with its name; the Coca-Cola-like one `other_elimination_item` with `ConsolidationEliminations`; members that add up with an `IntersegmentElimination` member say `intersegment_elimination_member`; a Caterpillar-like outside-sales filing `outside_sales`; Johnson & Johnson-like members that add up `no_elimination`; members that add up with an `Eliminations` member `elimination_member`; with both a standard and a custom elimination closing the gap, the standard one is named; an `IntercompanyEliminations` member on a product axis, or one-axis on the product axis beside a segment gap it would close, leaves the segment flag and evidence `null`; an elimination-named item whose role is not `reconciling` (a segments' sum) does not set it.

Exit: tests green; lint clean.

**Step 3. Results on the eight companies.** On the restored snapshot (`warren-20261201T104217Z`), `main` against this branch, as of 2026-10-30: `revenue-parts show --years 9 --json` for each company, compared with `intersegment_evidence` set aside. Exit: no other difference.

## Results (dec.04.2026)

- **Byte for byte the same** on all eight companies once `intersegment_evidence` is set aside, so Step 1 changes no real output (no newest filing today repeats a member only in a comparative year) and Step 2 changes no flag.
- **The evidence, per axis read** (axis entries counted wherever the `show --json` output holds one): Coca-Cola `intersegment_elimination_member` 6, `elimination_member` (`Eliminations`) 24, `other_elimination_item` (`ConsolidationEliminations`) 10 (its 40 gross segment axes); Exxon `intersegment_elimination_item` 14 (the 14 gross periods from v0.10.90), `no_elimination` 21; Caterpillar `outside_sales` 20; Apple, Microsoft, Walmart, P&G and Johnson & Johnson `no_elimination` only; every other axis `null`.
- Tests: `tests/fundamentals/test_revenue_parts.py` 165 pass; ruff clean. Rechecked after the review changes: still the same on all eight companies apart from the two new fields.

## Design review (dec.04.2026)

- **Explainer** (14 guesses). Taken: which reconciling items count, the caps returning `null`, "a member in the split", the tie-break of `(period_end, quarters)` (a 10-K's year wins over its fourth quarter at the same end; both have the same members), the derived Q4 case, the test order spelled out. Not restated: `members_match_newest` is `null` on a period that is not derived and false when there is no newest split, as since v0.10.77.
- **Analyst: READY.** Checked: the order changes only the code, never the flag; "adds up with no elimination means net" holds on Exxon 10-Q 0000034088-21-000051; the item 1 fix on Johnson & Johnson 10-K 0000200406-24-000013 (year and fourth quarter at one end date: the year is picked, same members); FSN dates are month ends, so 52/53-week filers sort right. Taken: Coca-Cola also files the member `IntersegmentElimination` (27 rows), now its own code; Caterpillar's mixed line pinned by a test and stated; Exxon's per-segment eliminations exist on three axes (below).
- **Professor: CHANGES NEEDED, all taken (documentation).** `ConsolidationEliminations` can be a standard us-gaap or srt member, so it is no longer called custom; the line between codes is "names intersegment sales" against "eliminations of any kind"; names are compared without a namespace (said in the code and above); members split the same way as items. `IntersegmentEliminationMember` is us-gaap, not srt. Glossary idea for the app noted in Product impact.
- **Product lead: CHANGES NEEDED, all taken.** A sentence for the member case; `intersegment_evidence_name` added so the app never repeats the name test; the lead's Spanish below.

## Alternatives considered

- **Match only the standard `IntersegmentElimination`.** Proposed by the professor on PR #721 and rejected there: Coca-Cola's eliminations are custom (`ConsolidationEliminations`, `Eliminations`), so its gross years would read as not known and its correct comparisons would lose their basis check. Naming the evidence gives the precision without losing Coca-Cola.
- **A confidence score instead of a code.** A number would look like a measurement; the evidence is categorical and the app needs a sentence per case. Rejected.
- **Fix item 1 inside `_filing_view`** (always read the newest period). Every other caller already passes one period's rows (`_in_period`), and `_filing_view` also serves derived quarters' parts; one filter at the one caller that passes history is smaller.

## Left open on #722

- **Item 3, compare on outside-customer sales (ASC 280-10-50-22(a)).** Warren's stored data has nothing to build on: Exxon's FY2025 10-K (0000034088-26-000045) stores the segment × region halves on `Revenues`, the `OperatingSegments` sum, the elimination and corporate items, and nothing per segment on `OperatingSegmentsExcludingIntersegmentElimination`. The filing itself does give each segment's intersegment elimination, on three axes (segment × US/NonUs × `IntersegmentEliminationMember`; Upstream NonUs −36,769M, so outside sales 55,662 − 36,769 = 18,893M, equal to its three product rows; analyst, from the filing's XBRL), which the FSN loader drops (`fsn_client.py`, at most two axes). Lifting that cap for this one pattern would make item 3 buildable; a loader change, kept open on #722.
- **Item 4, Exxon's flattened 10-Q members (2018–2022)** such as `UpstreamNonUs`: needs the custom member names parsed into segment and region; a larger change, kept for its own track.

## Files to change

- `domains/fundamentals/revenue_parts.py`: `_own_period_rows`, `_period_dict`, `INTERSEGMENT_EVIDENCE`, `_include_intersegment`, `_axis_dict`.
- `tests/fundamentals/test_revenue_parts.py`.
- `docs/designs/backlog-722-intersegment-evidence.md` (this doc); on merge `docs/versions.md`, `docs/team-sync.md`.

## Product impact

- **Brief questions:** Q5 and Q3 (the revenue-parts box in card B, `docs/designs/f2-input-charts.md`) and Q14 (Exxon), as v0.10.90. Nothing changes what a student sees today.
- **Added:** `intersegment_evidence` on every axis of `revenue_parts` and `revenue_parts_series(...).periods[].axes`: `outside_sales`, `no_elimination`, `intersegment_elimination_member`, `elimination_member`, `intersegment_elimination_item`, `other_elimination_item`, or `null` exactly when `members_include_intersegment` is `null`. For the *Fuente* panel when the hatched gap holds eliminations; diagnostic otherwise. Also `intersegment_evidence_name`, the filed name behind the four elimination codes. The product lead's Spanish (the `{item}` and `{member}` are `intersegment_evidence_name`):
  - `intersegment_elimination_item`: "Los segmentos suman más que los ingresos de la empresa porque incluyen las ventas que se hacen entre ellos. La empresa lo indica en su reporte: resta esas ventas con la partida estándar de eliminación entre segmentos."
  - `other_elimination_item`: "Los segmentos parecen incluir ventas entre ellos, por eso suman más que los ingresos de la empresa. Warren lo deduce del nombre de una partida que la empresa resta para llegar al total («{item}»). Revisa el reporte para confirmarlo."
  - `intersegment_elimination_member` and `elimination_member`: "Uno de los segmentos, «{member}», resta las ventas entre segmentos, así que los demás las incluyen." (`elimination_member` adds: "Warren lo deduce del nombre: revisa el reporte para confirmarlo.")
  - `outside_sales`, `no_elimination`: diagnostic; no sentence needed. Glossary idea (professor): "ventas entre segmentos: ventas entre divisiones de la misma empresa, incluidas en los totales por segmento y eliminadas al consolidar (ASC 280-10-50-30)." 
- **Unchanged:** `members_include_intersegment`, `intersegment_basis_differs`, `q4_intersegment_differs`, every value. `presentation.members_match_newest` can now only be false when the newest period's own split differs (no real case changes).
- **Item 5, for the app:** a year with `members_include_intersegment` `null` against one with `false` (or `true`) gives no `intersegment_basis_differs`; the `null` year is one whose split neither adds up nor reconciles, and it already carries `split_not_reconciled`.
