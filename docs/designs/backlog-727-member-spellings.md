# Backlog #727: one member across its spellings, and two checks on the flat halves

Issue: https://github.com/sonderbot-ar/warren/issues/727 (items 1–3, from the review of PR #726) · Branch `backlog-727-member-spellings` · Version v0.10.93 when merged.

Status: Done (dec.04.2026). Merged as v0.10.93 (PR #731, merge `3da3048`); gatekeeper GO; CI green after pinning `opentelemetry-api` 1.45.0 (1.46.0, released the same day, broke FastAPI's telemetry in the app's tests). Follow-ups #732.

## Problem

1. **Exxon's corporate line has three spellings.** Its 10-Ks name it `Corporateandfinancingmember` (2020–2023) and `CorporateAndFinancingMember` (2024), its 10-Qs `CorporateAndFinancingMember` (2018 to May 2019) and `CorporateAndFinancing` (since August 2019). XBRL compares member names exactly, and no filing gives one period under two of them, so Warren sees no rename (a rename needs one period re-filed under a new name, `_relabels`). The year and its three quarters then name different members, and Exxon's derived fourth quarters of 2019, 2020 and 2021 say `q4_members_differ` instead of giving Q4 by segment. A student asking how Exxon's businesses did in the fourth quarter (brief Q5, Q10, Q14) gets an empty bar for three years.
2. **Tag choice after folding is not tested on purpose** (gatekeeper on #726). `_filing_view` picks the split's tag as the one with the most members; folding two flat halves into one segment lowers a tag's count, so the choice can flip. No test covers it.
3. **A new spelling of a half would pass silently** (gatekeeper on #726). `flat_half` reads only `NonUs`, `NonUS`, `UnitedStates`, `US`. If Exxon wrote `UpstreamNonus` one quarter, the segment would show as its two pieces and nothing would say why.

Store-wide (the dec.01 snapshot, every company, every axis), names that are equal after case-folding and dropping a trailing "Member": Exxon's corporate line (three spellings, segment axis), Exxon's `ChemicalNonUs`/`ChemicalNonUS` and `DownstreamNonUs`/`DownstreamNonUS` (flat halves, already summed into their segment before this rule sees them), and Caterpillar's `Oilandgas`/`OilAndGas` (on `Enduserapplication`, an axis Warren does not show).

## The rule

- `spelling_key(member)`: the name case-folded, without a trailing "member". `Corporateandfinancingmember`, `CorporateAndFinancingMember` and `CorporateAndFinancing` share `corporateandfinancing`.
- On one axis, over the filings that history reads (the four parts of a derived quarter; for the year-on-year comparison, every period of the company as of `as_of`), names with one key are one member, written as the spelling of the newest filing that uses one (`_spellings`), by filing day then tier (a same-day amendment after its original, #714). Only filings on or before `as_of` are read. Two guards, each blocking the whole key on that axis:
  - **A filing whose split (on the split's tag) gives two of the spellings side by side** makes them two members as filed.
  - **The newest filing day and tier that uses the key gives two spellings** (filings on one day are not ordered, #711).
- The folds join the relabels already found (`_renames`, #700, #711, #714): one map, old name → newest name. A name is relabelled as filed or under its newest spelling, then respelled, until nothing changes; a name the two maps would send round a loop keeps its own. Every place that reads renames (a derived quarter's presentation, the year-on-year match and its `rename_clash`) reads the folds the same way. `rename_conflict` stays about relabels only: a respelling is never contradictory.
- **A series gives each member one name** (product lead): every member of `revenue_parts_series` (and of `revenue_parts`, where it equals `member`) **adds** `series_member`, its filed name, or for a member the series' periods spell differently, the spelling of the newest period that uses one. `member_order` and the series' `members_change` note use `series_member`, so a respelling is no members change and one member keeps one place and colour. A key that one period gives twice on one axis stays two members.
- Every `member_renamed` note **adds** `respelled` (bool): true when the two names differ only in spelling (`spelling_key` equal), so the app can say "written differently" instead of "renamed".

Why a spelling rule and not a list of Exxon's names: companies are data (Decision 11, guardrail 2), and the rule needs no name. Why so narrow (case and a trailing "Member" only): XBRL itself compares names exactly (XML names are case-sensitive), so this fold is an analyst's normalisation, not something the standard grants. It is defensible because the SEC asks filers to keep custom concepts stable ("custom concepts should be re-used as much as possible", EDGAR XBRL Guide §5.6.2), so a change of letter case alone is not a new business line. The trailing "member": the SEC requires a custom member's name to end in `Member` (EDGAR XBRL Guide §5.7, EFM §6.7.27), and the SEC's notes data sets trim one trailing `Member` or `Domain` from each name (FSN readme, Figure 4). Exxon's element is `xom:CorporateandfinancingmemberMember` (label "Corporate And Financing [Member]", xom-20211231.xsd), so the stored name keeps a second, lower-case "member" that the trim does not catch. "Domain" is not dropped: a domain is an axis's whole, never one of its parts, and no stored name ends in it. Anything wider (`Corporate` against `CorporateAndFinancing`, plural forms) could join two real members.

## Plan

**Step 0. This doc** (and the design review).

**Step 1. One member across its spellings** (`domains/fundamentals/revenue_parts.py`, `tests/fundamentals/test_revenue_parts.py`).

- `spelling_key`, `_spellings`, `_with_spellings`, `_rename_note`; `_renames` returns relabels and folds together; module docstring rule 5.
- Tests: `spelling_key` edge names (`Member` alone stays, `NonUsMember`); a year spelled `Corporateandfinancingmember` and three quarters spelled `CorporateAndFinancing` give a derived Q4 under the newest spelling, with `member_renamed` `respelled: true` on the view; one filing giving both spellings keeps two members and refuses Q4 (`q4_members_differ`); two spellings on the newest day fold nothing; a year-on-year change across spellings matches the member and its note says `respelled: true`; a relabel then a respelling (`A` → `Bee`, then `BEE`) and a respelling then a relabel resolve to one newest name; a relabel of different names keeps `respelled: false`; no loop.

**Step 2. Tag choice after folding** (gatekeeper #726, test only): a filing where the contract-revenue tag has four members, two of them flat halves of one segment, and `us-gaap:Revenues` (first in the concept map) has three plain members. After folding the contract tag has three: a tie, which `Revenues` wins on priority. With `Revenues` at two members, the contract tag wins with its halves summed.

**Step 3. Unpaired half names** (gatekeeper #726): `unpaired_flat_halves(conn)` lists, over every stored filing, one-axis members on a segment axis that look like a half and are never read as one: `no_partner`, a name `flat_half` reads that no filing gives beside its other half (same filing, tag, period and segment); `spelling_not_read`, a name ending, case-folded, in `nonus` or `unitedstates` that `flat_half` does not read (`UpstreamNonus`). Each entry: `ticker`, `cik`, `axis`, `member`, `reason`, `segment`, `region` (null for `spelling_not_read`), `filings`, `first_filed`, `last_filed`. Command `python -m domains.fundamentals revenue-parts halves [--json]`. A bare `us` ending is not listed (it would catch `Plus`, `Bonus`).

**Step 4. Results on the eight companies.** On the restored snapshot (`warren-20261201T104217Z`), `main` against this branch, as of 2026-10-30, `revenue-parts show --years 9 --json` for every company, ignoring the new `respelled` field. Exit: only Exxon differs.

## Results (dec.04.2026)

On the restored snapshot `warren-20261201T104217Z`, as of 2026-10-30, `revenue-parts show --years 9 --json`, `main` against this branch:

- **Apple, Microsoft, Coca-Cola, J&J, P&G, Walmart, Caterpillar:** byte for byte the same apart from the two added fields (`respelled` false on every existing `member_renamed`; `series_member` equal to `member` everywhere).
- **Exxon, the fourth quarters of 2019, 2020 and 2021 are derived by segment**, each adding up to its total (checked by the analyst from the 10-K 0000034088-22-000011 less the three 10-Qs, to the million): FY2019 Q4 Downstream 51,268M, Chemical 6,412M, Upstream 5,333M, corporate 11M (total 63,024M); FY2020 Q4 35,574M, 6,489M, 3,665M, 10M (45,738M); FY2021 Q4 64,695M, 9,563M, 6,933M, 114M (81,305M; corporate is 30M for the year less −96M, 5M and 7M, as filed: the Q1 2021 10-Q reads "Corporate and financing (96)").
- **Exxon's series:** the corporate line has one `series_member`, `CorporateAndFinancing`, in every period; `member_order` lists it once (7 segment members, was 9 names). The series' `members_change` notes for the spelling alone (FY2018 Q2, and what the new Q4s would have added) are gone.
- **The 2021 flip-flop (analyst):** FY2021 Q4 is derived on Exxon's old segments (Downstream, Chemical), since the FY2021 10-K and all three 2021 10-Qs used them, while FY2021 Q2 and Q3 shown in the series are read from the recast 2022 10-Qs (Energy Products, Chemical Products, Specialty Products). So the series says `members_change` at FY2021 Q4 and again at FY2022 Q1. Each number is right on its own basis; the app should show these as a change of segments, which it is.
- **Unpaired halves:** `revenue-parts halves` lists Walmart's `WalmartUS` (23 filings) and `SamsClubUS` (7), `no_partner`; no `spelling_not_read`.
- Tests: 3,399 passed, 10 skipped; ruff clean.

## Alternatives considered

- **Fold every name everywhere when reading a filing** (rename members in `_filing_view`). Simpler, but then no output shows the name as filed, and two members a filing gives side by side (`Oilandgas` and `OilAndGas` if a filer did that) would merge silently. Rejected: the fold applies only where two filings are compared, and the filed name stays visible (`filed_as`).
- **A list of Exxon's spellings.** Breaks on the next spelling; companies are data (Decision 11). Rejected.
- **A looser match** (edit distance, plurals, dropping "and"). Could join real members (`Product` and `Products` are different lines at some filers). Rejected.
- **Leave the series' `members_change` and `member_order` on filed names** (first draft). The product lead objected: the new derived quarters would then raise a false "the parts changed" note and give the corporate line two colours. Taken: `series_member`.
- **Rename members in the output to one spelling.** Hides what was filed and breaks `member` meaning "as filed" in a single period's answer. Rejected for `series_member`, which adds a name without changing one.

## Files to change

- `domains/fundamentals/revenue_parts.py`: `spelling_key`, `_spellings`, `_with_spellings`, `_rename_note`, `_renames`, `_series_names`, `_member_order`, `_members_change`, `unpaired_flat_halves`; docstring rule 5.
- `domains/fundamentals/__main__.py`: `revenue-parts halves`.
- `tests/fundamentals/test_revenue_parts.py`.
- This doc; on merge `docs/versions.md`, `docs/team-sync.md`, `docs/build-plan.md` (no milestone row; backlog item).

## Product impact

Brief Q5 and Q14 (Exxon and OPEC), through the revenue-parts box in card B (`docs/designs/f2-input-charts.md`). Not Q10: no Microsoft name is respelled.

- **Exxon's fourth quarters of 2019, 2020 and 2021 now have a split by segment**, derived as the year less its three quarters, where the box showed an empty bar with `q4_members_differ`.
- **Added field `series_member`** on every member of `revenue_parts_series` and `revenue_parts` (equal to `member` in a single period's answer): key the chart's colours, legend and "Ver las cifras" rows on it. `member_order` lists `series_member` names, and the series' `members_change` compares them, so a respelling never shows as a change in the parts. `member` stays the filed name (or, on a derived quarter, the newest spelling among its four parts).
- **Added param `respelled`** (bool) on every `member_renamed` note (on a derived quarter's source views, on an axis's `change` and on a member's `change`). When true, show no note in the box or on card B; in the *Fuente* panel only (product lead): "En los datos XBRL, {empresa} escribe la etiqueta de este {segmento|producto|región} de dos formas ({member} y {filed_as}). Es la misma parte; Warren las trata como una sola." `{empresa}` comes from the app's company name for the ticker; the noun from the axis's `kind`. When false, the renamed sentence (front-end catalogue, to come).
- **Labels:** members carry no label field today; the app's label is built from `series_member`, so both spellings show as one name.
- **Exxon 2021:** FY2021 Q4 is on the old segments and its neighbours on the new ones, so `members_change` fires at FY2021 Q4 and FY2022 Q1. That is a real change of segment basis, not a spelling.
- New command `revenue-parts halves` is for the engine team only; no app call. Nothing renamed or removed.

## Design review (dec.04.2026)

- **Analyst: READY.** Recomputed the three Exxon Q4s from the stored rows, to the million; the Q1 2021 −96M corporate line is as filed (EDGAR R page of 0000034088-21-000024). Across every company and axis, four groups share a key (Exxon's corporate line, two Exxon flat halves already summed, Caterpillar's `Oilandgas`/`OilAndGas` on an axis Warren does not show), all truly one member each, none given twice in one filing. Year-on-year: seven companies identical with folds stubbed out. Taken: the reason for "Member" corrected (the element is `CorporateandfinancingmemberMember`); the 2021 flip-flop stated (Results, Product impact); one name per member across a series (with the product lead).
- **Professor: SOUND.** Taken: XBRL compares names exactly, so the fold is a normalisation, cited to EDGAR XBRL Guide §5.6.2 (reuse custom concepts), §5.7 (members end in `Member`) and the FSN readme (one `Member` or `Domain` trimmed); why "Domain" is not dropped. DQC 0216 could not be opened (xbrl.us is outside this environment's network), so the lesson does not quote it. Not taken now: matching the filer's label (`tlabel`) before folding: Warren does not load the FSN TAG file; the side-by-side and newest-day guards cover the risk on today's data (analyst: no false join).
- **Product lead: NOT READY, then taken.** (3) fold spellings in the series' `members_change`: done through `series_member`; (4) one id and one place per member in a series: `series_member`, tested; (5) one label: the app labels from `series_member`; (2) the Spanish sentence rewritten and moved to *Fuente* only; (7) Q10 dropped.
- **Explainer** (16 guesses). Taken: which filings and `as_of` the fold reads; the guard on the split's tag; day and tier; a guard blocks the whole key; `rename_conflict` reads relabels only; the Step 2 and Step 3 details and the `halves` output; a bare `us` ending not listed. The derived quarter's spelling is the newest among its four parts (two say `Corporateandfinancingmember` because the FY2021 10-K, filed 2022-02-23, is their newest part; FY2021 Q4's newest part is the Q1 2022 10-Q); `series_member` gives the app one name regardless.
