# Backlog #727: one member across its spellings, and two checks on the flat halves

Issue: https://github.com/sonderbot-ar/warren/issues/727 (items 1–3, from the review of PR #726) · Branch `backlog-727-member-spellings` · Version v0.10.93 when merged.

Status: In progress (dec.04.2026).

## Problem

1. **Exxon's corporate line has three spellings.** Its 10-Ks name it `Corporateandfinancingmember` (2020–2023) and `CorporateAndFinancingMember` (2024), its 10-Qs `CorporateAndFinancingMember` (2018 to May 2019) and `CorporateAndFinancing` (since August 2019). XBRL compares member names exactly, and no filing gives one period under two of them, so Warren sees no rename (a rename needs one period re-filed under a new name, `_relabels`). The year and its three quarters then name different members, and Exxon's derived fourth quarters of 2019, 2020 and 2021 say `q4_members_differ` instead of giving Q4 by segment. A student asking how Exxon's businesses did in the fourth quarter (brief Q5, Q10, Q14) gets an empty bar for three years.
2. **Tag choice after folding is not tested on purpose** (gatekeeper on #726). `_filing_view` picks the split's tag as the one with the most members; folding two flat halves into one segment lowers a tag's count, so the choice can flip. No test covers it.
3. **A new spelling of a half would pass silently** (gatekeeper on #726). `flat_half` reads only `NonUs`, `NonUS`, `UnitedStates`, `US`. If Exxon wrote `UpstreamNonus` one quarter, the segment would show as its two pieces and nothing would say why.

Store-wide (the dec.01 snapshot, every company, every axis), names that are equal after case-folding and dropping a trailing "Member": Exxon's corporate line (three spellings, segment axis), Exxon's `ChemicalNonUs`/`ChemicalNonUS` and `DownstreamNonUs`/`DownstreamNonUS` (flat halves, already summed into their segment before this rule sees them), and Caterpillar's `Oilandgas`/`OilAndGas` (on `Enduserapplication`, an axis Warren does not show).

## The rule

- `spelling_key(member)`: the name case-folded, without a trailing "member". `Corporateandfinancingmember`, `CorporateAndFinancingMember` and `CorporateAndFinancing` share `corporateandfinancing`.
- On one axis, over the filings that history reads (the four parts of a derived quarter, or a company's periods for the year-on-year comparison), names with one key are one member, written as the spelling of the newest filing that uses one (`_spellings`). Two guards:
  - **A filing that gives two of the spellings side by side** makes them two members as filed: no fold for that key.
  - **The newest filing day that uses the key gives two spellings** (filings on one day are not ordered, #711): no fold.
- The folds join the relabels already found (`_renames`, #700, #711, #714): one map, old name → newest name. A name is relabelled as filed or under its newest spelling, then respelled, until nothing changes; a name the two maps would send round a loop keeps its own. Every place that reads renames (a derived quarter's presentation, the year-on-year match, rename clashes) reads the folds the same way.
- Every `member_renamed` note **adds** `respelled` (bool): true when the two names differ only in spelling (`spelling_key` equal), so the app can say "written differently" instead of "renamed".

Why a spelling rule and not a list of Exxon's names: companies are data (Decision 11, guardrail 2), and the rule needs no name. Why so narrow (case and a trailing "Member" only): those are the two ways the SEC's own tools and taxonomies differ on a member's local name (the US GAAP taxonomy always ends members in `Member`, filers often drop it, and a custom element's case is the filer's choice). Anything wider (`Corporate` against `CorporateAndFinancing`, plural forms) could join two real members.

## Plan

**Step 0. This doc** (and the design review).

**Step 1. One member across its spellings** (`domains/fundamentals/revenue_parts.py`, `tests/fundamentals/test_revenue_parts.py`).

- `spelling_key`, `_spellings`, `_with_spellings`, `_rename_note`; `_renames` returns relabels and folds together; module docstring rule 5.
- Tests: `spelling_key` edge names (`Member` alone stays, `NonUsMember`); a year spelled `Corporateandfinancingmember` and three quarters spelled `CorporateAndFinancing` give a derived Q4 under the newest spelling, with `member_renamed` `respelled: true` on the view; one filing giving both spellings keeps two members and refuses Q4 (`q4_members_differ`); two spellings on the newest day fold nothing; a year-on-year change across spellings matches the member and its note says `respelled: true`; a relabel then a respelling (`A` → `Bee`, then `BEE`) and a respelling then a relabel resolve to one newest name; a relabel of different names keeps `respelled: false`; no loop.

**Step 2. Tag choice after folding** (gatekeeper #726, test only): a filing where tag T1 has four members, two of them flat halves of one segment, and tag T2 has three plain members. After folding T1 has three; the tie goes to the concept map's priority. The test pins both cases: T1 wins on priority when tied, T2 wins when T1 falls below it.

**Step 3. Unpaired half names** (gatekeeper #726): `unpaired_flat_halves(conn)` lists, for every company, one-axis segment members whose name `flat_half` reads as a half and that no filing pairs with its partner (same filing, tag and period), with the filings that give them; command `python -m domains.fundamentals revenue-parts halves [--json]`. Today: Walmart's `WalmartUS` and `SamsClubUS`. A new spelling (`UpstreamNonus`) would not be read as a half at all, so the check also lists one-axis segment members that end, case-folded, in `nonus` or `us` without being a `flat_half` (`Nonus`, `NONUS`): a spelling the rule misses shows up here.

**Step 4. Results on the eight companies.** On the restored snapshot (`warren-20261201T104217Z`), `main` against this branch, as of 2026-10-30, `revenue-parts show --years 9 --json` for every company, ignoring the new `respelled` field. Exit: only Exxon differs.

## Results so far (dec.04.2026, Step 1 prototype)

- Apple, Microsoft, Coca-Cola, J&J, P&G, Walmart, Caterpillar: byte for byte the same apart from `respelled` on existing `member_renamed` notes (all `false`).
- Exxon: the fourth quarters of 2019, 2020 and 2021 are now derived by segment, each adding up to its total: FY2019 Q4 Downstream 51,268M, Chemical 6,412M, Upstream 5,333M, corporate 11M (total 63,024M); FY2020 Q4 35,574M, 6,489M, 3,665M, 10M (45,738M); FY2021 Q4 64,695M, 9,563M, 6,933M, 114M (81,305M; corporate is 30M for the year less −96M, 5M and 7M, as filed). The series' own `members_change` notes, which compare names as filed from one period to the next, now also list the corporate line's spelling at each derived quarter.

## Alternatives considered

- **Fold every name everywhere when reading a filing** (rename members in `_filing_view`). Simpler, but then no output shows the name as filed, and two members a filing gives side by side (`Oilandgas` and `OilAndGas` if a filer did that) would merge silently. Rejected: the fold applies only where two filings are compared, and the filed name stays visible (`filed_as`).
- **A list of Exxon's spellings.** Breaks on the next spelling; companies are data (Decision 11). Rejected.
- **A looser match** (edit distance, plurals, dropping "and"). Could join real members (`Product` and `Products` are different lines at some filers). Rejected.
- **Fold the series' `members_change` and `member_order` too.** The series compares names as filed from one period to the next and already lists relabels there; changing that is a contract change for the chart's colours. Left as filed; a follow-up if the app wants one colour per member across spellings.

## Files to change

- `domains/fundamentals/revenue_parts.py`: `spelling_key`, `_spellings`, `_with_spellings`, `_rename_note`, `_renames`, `unpaired_flat_halves`; docstring.
- `domains/fundamentals/__main__.py`: `revenue-parts halves`.
- `tests/fundamentals/test_revenue_parts.py`, `tests/fundamentals/test_main.py` (or the existing CLI test file).
- This doc; on merge `docs/versions.md`, `docs/team-sync.md`, `docs/build-plan.md` (no milestone row; backlog item).

## Product impact

Brief Q5, Q10 and Q14 (Exxon and OPEC), through the revenue-parts box in card B (`docs/designs/f2-input-charts.md`).

- **Exxon's fourth quarters of 2019, 2020 and 2021 now have a split by segment**, derived as the year less its three quarters, where the box showed an empty bar with `q4_members_differ`.
- **Added param:** every `member_renamed` note (on a derived view, on an axis change and on a member's change) gains `respelled` (bool). When true, the two names are one name spelled differently; suggested Spanish: "{empresa} escribe el nombre de esta parte de otra forma en otros reportes; es la misma parte." When false, the existing renamed sentence. Nothing renamed or removed.
- A derived quarter shows the corporate line under the newest spelling among its four parts' filings, so two of Exxon's derived quarters say `Corporateandfinancingmember` and one `CorporateAndFinancing`. Show a member's label, never its filed name, as today.
- The series-level `members_change` note keeps comparing filed names, so it now also fires at Exxon's derived fourth quarters (corporate line respelled). The app should not show it as a business change when every added and removed name pairs by `spelling_key`; a follow-up can give that note a `respelled` list if the app wants it.
- New command `revenue-parts halves` is for the engine team only; no app call.
