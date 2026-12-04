# Backlog #722 items 1, 2 and 5: the newest split from its own period, and which test says a segment is gross

Issue: https://github.com/sonderbot-ar/warren/issues/722 (follow-ups from the review of PR #721, backlog #708 item 1) · Branch `backlog-722-intersegment-signal` · Version v0.10.91 when merged.

Status: In progress (dec.04.2026).

## Problem

Two gatekeeper and professor notes on PR #721, both in `domains/fundamentals/revenue_parts.py`:

1. **The newest split mixes periods (item 1, gatekeeper).** For a derived fourth quarter, `_period_dict` asks whether its members are the newest filed split's members (`presentation.members_match_newest`). It reads that split with `_filing_view(rows, axis, accession)` over the company's whole history. A filing repeats earlier periods as comparatives (a 10-K's segment note gives three years), and `_filing_view` keeps one row per member and form, whichever period is read last. Only the member *set* is used, so a member filed only for a comparative year (a segment dropped two years ago) joins the newest split's members and `members_match_newest` turns false although the newest period's split is the same. No real period shows it today (Step 3), but it is wrong by construction.
2. **The "Elimination" signal is a substring, and nothing says which test fired (item 2, professor and gatekeeper).** `members_include_intersegment` (v0.10.90) is true when a reconciling item or a member whose filed name holds "Elimination" closes the gap. The standard us-gaap member `IntersegmentElimination` is the clearest evidence; a custom name (Coca-Cola's `ConsolidationEliminations` item, its `Eliminations` member) is weaker. The app and a reviewer cannot tell which one decided, and no test pins that an elimination filed outside the segment axis cannot flip the flag.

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

- `_include_intersegment` returns `(flag, evidence)`. The order of the tests is unchanged except that the standard item is tried before the substring, so the flag itself is the same on every input:
  1. the members are sales to outside customers: `false`, `outside_sales`;
  2. the split adds up: `true`, `elimination_member` when a member of the split holds "Elimination"; else `false`, `no_elimination`;
  3. the gap is closed by reconciling items: `true`, `intersegment_elimination_item` when `IntersegmentElimination` is among them; else `true`, `other_elimination_item` when another one holds "Elimination";
  4. otherwise `null`, `null`; and `null`, `null` on product and region axes.
- New constant `INTERSEGMENT_EVIDENCE` lists the five codes.
- Output, added: every axis gets `intersegment_evidence` beside `members_include_intersegment` (one of the five codes, or `null` exactly when the flag is `null`). Nothing renamed or removed; no number changes.

Tests: the Exxon-like filing says `intersegment_elimination_item`; the Coca-Cola-like one `other_elimination_item`; a Caterpillar-like outside-sales filing `outside_sales`; Johnson & Johnson-like members that add up `no_elimination`; members that add up with an `Eliminations` member `elimination_member`; with both a standard and a custom elimination closing the gap, the standard one is named; an `IntercompanyEliminations` member on a product axis, or one-axis on the product axis beside a segment gap it would close, leaves the segment flag and evidence `null`; an elimination-named item whose role is not `reconciling` (a segments' sum) does not set it.

Exit: tests green; lint clean.

**Step 3. Results on the eight companies.** On the restored snapshot (`warren-20261201T104217Z`), `main` against this branch, as of 2026-10-30: `revenue-parts show --years 9 --json` for each company, compared with `intersegment_evidence` set aside. Exit: no other difference.

## Results (dec.04.2026)

- **Byte for byte the same** on all eight companies once `intersegment_evidence` is set aside, so Step 1 changes no real output (no newest filing today repeats a member only in a comparative year) and Step 2 changes no flag.
- **The evidence, per axis read** (axes counted wherever the JSON holds one, periods and series alike): Coca-Cola `elimination_member` 30, `other_elimination_item` 10 (its 40 gross segment axes); Exxon `intersegment_elimination_item` 14 (the 14 gross periods from v0.10.90), `no_elimination` 21; Caterpillar `outside_sales` 20; Apple, Microsoft, Walmart, P&G and Johnson & Johnson `no_elimination` only; every other axis `null`.
- Tests: `tests/fundamentals/test_revenue_parts.py` 165 pass; ruff clean.

## Alternatives considered

- **Match only the standard `IntersegmentElimination`.** Proposed by the professor on PR #721 and rejected there: Coca-Cola's eliminations are custom (`ConsolidationEliminations`, `Eliminations`), so its gross years would read as not known and its correct comparisons would lose their basis check. Naming the evidence gives the precision without losing Coca-Cola.
- **A confidence score instead of a code.** A number would look like a measurement; the evidence is categorical and the app needs a sentence per case. Rejected.
- **Fix item 1 inside `_filing_view`** (always read the newest period). Every other caller already passes one period's rows (`_in_period`), and `_filing_view` also serves derived quarters' parts; one filter at the one caller that passes history is smaller.

## Left open on #722

- **Item 3, compare on outside-customer sales (ASC 280-10-50-22(a)).** Exxon's gross filings store no per-segment outside-customer rows: its FY2025 10-K (0000034088-26-000045) has the segment × region halves on `Revenues`, the `OperatingSegments` sum and its product split, the elimination and corporate items, and nothing per segment on `OperatingSegmentsExcludingIntersegmentElimination`. A segment × region × outside-sales row would have three axes, which the FSN loader drops (at most two). Nothing to build on today's data.
- **Item 4, Exxon's flattened 10-Q members (2018–2022)** such as `UpstreamNonUs`: needs the custom member names parsed into segment and region; a larger change, kept for its own track.

## Files to change

- `domains/fundamentals/revenue_parts.py`: `_own_period_rows`, `_period_dict`, `INTERSEGMENT_EVIDENCE`, `_include_intersegment`, `_axis_dict`.
- `tests/fundamentals/test_revenue_parts.py`.
- `docs/designs/backlog-722-intersegment-evidence.md` (this doc); on merge `docs/versions.md`, `docs/team-sync.md`.

## Product impact

- **Brief questions:** Q5 and Q3 (the revenue-parts box in card B, `docs/designs/f2-input-charts.md`) and Q14 (Exxon), as v0.10.90. Nothing changes what a student sees today.
- **Added:** `intersegment_evidence` on every axis of `revenue_parts` and `revenue_parts_series(...).periods[].axes`: `outside_sales`, `no_elimination`, `elimination_member`, `intersegment_elimination_item`, `other_elimination_item`, or `null` exactly when `members_include_intersegment` is `null`. For the *Fuente* panel when the hatched gap holds eliminations; diagnostic otherwise. Suggested Spanish for the two `true` item cases, for the lead to revise: "La empresa presenta una eliminación entre segmentos (IntersegmentElimination), así que los segmentos incluyen ventas entre ellos" and "La empresa presenta una partida de eliminaciones con nombre propio ({item}), así que los segmentos incluyen ventas entre ellos".
- **Unchanged:** `members_include_intersegment`, `intersegment_basis_differs`, `q4_intersegment_differs`, every value. `presentation.members_match_newest` can now only be false when the newest period's own split differs (no real case changes).
- **Item 5, for the app:** a year with `members_include_intersegment` `null` against one with `false` (or `true`) gives no `intersegment_basis_differs`; the `null` year is one whose split neither adds up nor reconciles, and it already carries `split_not_reconciled`.
