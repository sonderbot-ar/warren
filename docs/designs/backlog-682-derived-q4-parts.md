# Backlog #682: the four parts behind a derived fourth quarter (filings and values)

Issue: https://github.com/sonderbot-ar/warren/issues/682 (front-end request, from `docs/designs/f2-revenue-parts.md`) · Branch `backlog-682-derived-q4-parts` · Version v0.10.77 when merged.

Status: Done (dec.01.2026). Merged as v0.10.77 (PR #684, merge `1657693`); gatekeeper GO, CI green. Follow-ups in #685.

## Problem

v0.10.76 (#472) gives revenue by segment, product and region for any fiscal quarter or year (`domains/fundamentals/revenue_parts.py`). Most companies never file a fourth quarter: the 10-K gives the year, so Warren derives Q4 = FY − Q1 − Q2 − Q3 per member (rule 5 of the module). Today a derived axis shows only `derived: true` and one `filing`, the 10-K. Example from the issue: Apple FY2025Q4 as of 2026-10-30, iPhone 49,025M, derived, with only 10-K 0000320193-25-000079 shown.

The student app opens a *Fuente* and *Fórmula* panel for every figure (design principle 2, `docs/product/design-principles.md`). For a derived bar it needs the four values and the four filings, and the app must not look them up itself or do the subtraction. The issue blocks Step 2 (the build) of the front-end track `f2-revenue-parts`.

## Plan

**Step 0. This doc.**

**Step 1. Give the parts** (`domains/fundamentals/revenue_parts.py`, `domains/fundamentals/__main__.py`):

- *The split* of a period on an axis is the set of members and their values that one filing gives (the module docstring, rule 3). `derive_q4` derives only when no later filing changed any of the four splits, members or values within rounding (`_unchanged`); when the four splits sit on different tags, only when each split's total is Warren's revenue for its period; and only when all four have the same members (else the whole axis is refused, `q4_members_differ`; the module docstring now says so). Its total is FY − Q1 − Q2 − Q3 of the four totals (tested in `test_q4_is_the_year_less_three_quarters`).
- `derive_q4` keeps the four splits it subtracted on the view it returns, as `sources`: (`FY`, view), (`Q1`, view), (`Q2`, view), (`Q3`, view). Each is the view the subtraction already used: the newest filing as of `as_of` that reports the period on that axis (rule 2). Each source also keeps `first_filing`, the oldest filing that reports that split, and its own notes (`member_forms_disagree` when a filing gives a member two values).
- Each axis in `revenue_parts(...)` and in each period of `revenue_parts_series(...)` gains:
  - `formula_id`: `"q4_year_less_three_quarters"` on a derived axis, else `null`.
  - `derived_from`: on a derived axis, four entries in the order FY, Q1, Q2, Q3, each `{fiscal_period, period (Warren's label, e.g. FY2025Q1), sign (+1 for FY, −1 for the quarters), tag, total, filing, first_filing, notes}`. `filing` and `first_filing` have the shape the axis's `filing` already has (`_filing_dict`: `form`, `accession_no`, `filed_at`, `url`, `filer`). `filing` is the one whose figures are subtracted; `first_filing` is the one that first reported them (the same filing until a later report repeats the period as a comparative). `notes` are that split's own notes. `null` when not derived.
- Each member gains `derived_from`: on a derived axis, the member's four values in the same order, `{fiscal_period, period, sign, value, tag, filing, first_filing}`, so `value = Σ sign × value`; `null` when not derived. A derived axis whose four tags differ keeps its joined `tag` (`A − B − C − D`, as in v0.10.76); each part names its own.
- The axis's own `filing` (the 10-K) is unchanged, so nothing the app reads today moves.
- `revenue-parts show` prints the four filings under a derived axis, each marked `+` or `-` (ASCII).
- Tests (`tests/fundamentals/test_revenue_parts.py`): a derived Q4's axis gives the formula code and the four periods, signs, totals and accessions; each member's four values, forms and filing dates, and its value equals the signed sum of its four parts; each member part names the same tag and filings as the axis entry for its period; a filed year has no parts; a quarter repeated unchanged in a later 10-Q gives the later filing (the one the subtraction used) and keeps the first one; a note raised reading Q1 stays on Q1's source.
- Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green.

**Step 2. Check on the stored filings.** On the restored snapshot, `revenue-parts show --ticker AAPL --period FY2025Q4 --as-of 2026-10-30`: the four filings print. Then over the series of all eight companies on three dates (scratch script, not committed): every member of every derived axis equals FY − Q1 − Q2 − Q3 from its own `derived_from` to the dollar. Each filing is on or before the as-of date by construction (`_rows` reads only `filed_at <= as_of`); the script checks it anyway.

## Results

On the snapshot of dec.01.2026 (`warren-20261201T104217Z`):

- **Apple FY2025Q4 as of 2026-10-30** (the issue's example): both the segment and the product axes are derived; each lists the 10-K 0000320193-25-000079 (+) and three 10-Qs (−). The three quarters are cited from the FY2026 10-Qs (filed 2026-01-30, 05-01, 07-31), which repeat FY2025's quarters as comparatives, unchanged; `first_filing` names the FY2025 10-Qs that first reported them. iPhone 49,025M equals its four parts.
- **All eight companies, as of 2020-06-30, 2023-06-30 and 2026-10-30, three years each:** 42 derived axes, 166 members; every member equals the signed sum of its four parts to the dollar; no filing after its as-of date; no quarter part cited from a 10-K.
- **Over the last three years as of 2026-10-30,** 39 of the 56 source entries are quarters cited from a later comparative, so `first_filing` is the common case, not a corner.
- **Exxon's notes now reach the derived quarter.** Its product axis carries `member_forms_disagree` on the year (FY2022–FY2025) and on all three quarters (FY2024, FY2025); before this change a derived Q4 dropped them.

## Review notes

Design review dec.01.2026, no blockers.

- **Explainer**, GO with changes, 12 points. Taken: define *the split*, say how the total is derived, and say that differing members refuse the whole axis (module docstring rule 5 fixed to match the code); the joined tag of a mixed-tag axis; ASCII `-` in the print; the filing shape named by its function; the as-of check is a guarantee by construction. On the formula's label: the engine gives a code; the Spanish text (`=FY−1T−2T−3T` or similar) is the front-end's, in the app's copy. The build plan does not list backlog items, so only `docs/versions.md` and `docs/team-sync.md` change on merge.
- **Professor**, GO. The method is the Compustat one (annual less nine months), ASC 280-10-50-34 recasts are refused, and citing the filing whose figure is subtracted keeps the panel and the arithmetic equal. Taken: the idea of naming the first filing too (`first_filing`), since a student will ask why next year's 10-Q is the source. Rejected: renaming `half` in `_unchanged`; `_unit` returns half the rounding unit a filing states (`0.5 × 10^−decimals`), so the name is right. Left for the lesson and a backlog issue: a derived Q4 absorbs year-end adjustments (ASC 270-10-50-2; Mendenhall and Nichols 1988), and a cross-check of Q1 + Q2 + Q3 against the Q3 10-Q's nine-month column.
- **Product lead**, GO with changes. Taken: `tag` on each member part; each source split's notes (Exxon's `member_forms_disagree`, confirmed on the data above); a test that each member part's filing equals the axis entry for its period.

## Alternatives considered

- **Only the four filings on the axis, no values per member.** The app would still need each member's four values to show `=FY−T1−T2−T3` with numbers, and would have to look them up. Giving both costs a few lines.
- **Only the first filing of each period instead of the newest.** The figure subtracted is the newest filing's (rule 2), and they agree within rounding when Q4 is derived. Showing a different filing than the one whose number is used would make the *Fuente* panel and the arithmetic disagree in the last digit when rounding differs. Both are given instead.
- **A separate call for the parts.** One more round trip for every derived bar; the series already holds the four views in memory.

## Product impact

Serves brief Q5 (card B, the base quarters): the *Fuente* and *Fórmula* panel of a derived fourth-quarter bar. Adds `formula_id` and `derived_from` on each axis and `derived_from` on each member of `revenue_parts` and `revenue_parts_series`; renames and removes nothing. The formula code is new: the app needs a Spanish text for `q4_year_less_three_quarters` (the engine names periods FY, Q1, Q2, Q3; the app's own labels, such as 1T, are the front-end's). `first_filing` lets the panel say "first reported in X, repeated unchanged in Y". Each source's `notes` reuse the existing code `member_forms_disagree` (the only one a single filing's split raises); no new note code. Unblocks Step 2 of `f2-revenue-parts`.

## Files to change

`domains/fundamentals/revenue_parts.py`, `domains/fundamentals/__main__.py`, `tests/fundamentals/test_revenue_parts.py`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.
