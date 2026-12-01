# Backlog #682: the four parts behind a derived fourth quarter (filings and values)

Issue: https://github.com/sonderbot-ar/warren/issues/682 (front-end request, from `docs/designs/f2-revenue-parts.md`) · Branch `backlog-682-derived-q4-parts` · Version v0.10.77 when merged.

Status: In progress (dec.01.2026).

## Problem

v0.10.76 (#472) gives revenue by segment, product and region for any fiscal quarter or year (`domains/fundamentals/revenue_parts.py`). Most companies never file a fourth quarter: the 10-K gives the year, so Warren derives Q4 = FY − Q1 − Q2 − Q3 per member (rule 5 of the module). Today a derived axis shows only `derived: true` and one `filing`, the 10-K. Example from the issue: Apple FY2025Q4 as of 2026-10-30, iPhone 49,025M, derived, with only 10-K 0000320193-25-000079 shown.

The student app opens a *Fuente* and *Fórmula* panel for every figure (design principle 2, `docs/product/design-principles.md`). For a derived bar it needs the four values and the four filings, and the app must not look them up itself or do the subtraction. The issue blocks Step 2 (the build) of the front-end track `f2-revenue-parts`.

## Plan

**Step 0. This doc.**

**Step 1. Give the parts** (`domains/fundamentals/revenue_parts.py`, `domains/fundamentals/__main__.py`):

- `derive_q4` keeps the four splits it subtracted on the view it returns, as `sources`: (`FY`, view), (`Q1`, view), (`Q2`, view), (`Q3`, view). Each is the view the subtraction already used: the newest filing as of `as_of` that reports the period on that axis (rule 2). `derive_q4` only derives when no later filing changed the split (`_unchanged`), so this filing's figures equal the first filing's within rounding.
- Each axis in `revenue_parts(...)` and in each period of `revenue_parts_series(...)` gains:
  - `formula_id`: `"q4_year_less_three_quarters"` on a derived axis, else `null`.
  - `derived_from`: on a derived axis, four entries in the order FY, Q1, Q2, Q3, each `{fiscal_period, period (Warren's label, e.g. FY2025Q1), sign (+1 for FY, −1 for the quarters), tag, total, filing}`, where `filing` has the #140 shape already used for the axis (`form`, `accession_no`, `filed_at`, `url`, `filer`). `null` when not derived.
- Each member gains `derived_from`: on a derived axis, the member's four values in the same order, `{fiscal_period, period, sign, value, filing}`, so `value = Σ sign × value`; `null` when not derived.
- The axis's own `filing` (the 10-K) is unchanged, so nothing the app reads today moves.
- `revenue-parts show` prints the four filings under a derived axis, with + or −.
- Tests (`tests/fundamentals/test_revenue_parts.py`): a derived Q4's axis gives the formula code and the four periods, signs, totals and accessions; each member's four values, forms and filing dates, and its value equals the signed sum of its four parts; a filed year has no parts; a quarter repeated unchanged in a later 10-Q gives the later filing (the one the subtraction used).
- Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green.

**Step 2. Check on the stored filings.** On the restored snapshot, `revenue-parts show --ticker AAPL --period FY2025Q4 --as-of 2026-10-30 --json`: every member of every derived axis equals FY − Q1 − Q2 − Q3 from its own `derived_from` to the dollar, and each of the four filings was filed on or before the as-of date. Then the same check over the series of all eight companies (scratch script, not committed).

## Results

(Filled in after Step 2.)

## Alternatives considered

- **Only the four filings on the axis, no values per member.** The app would still need each member's four values to show `=FY−T1−T2−T3` with numbers, and would have to look them up. Giving both costs a few lines.
- **The first filing of each period instead of the newest.** The figure subtracted is the newest filing's (rule 2), and they agree within rounding when Q4 is derived. Showing a different filing than the one whose number is used would make the *Fuente* panel and the arithmetic disagree in the last digit when rounding differs.
- **A separate call for the parts.** One more round trip for every derived bar; the series already holds the four views in memory.

## Product impact

Serves brief Q5 (card B, the base quarters): the *Fuente* and *Fórmula* panel of a derived fourth-quarter bar. Adds `formula_id` and `derived_from` on each axis and `derived_from` on each member of `revenue_parts` and `revenue_parts_series`; renames and removes nothing. The formula code is new: the app needs a Spanish text for `q4_year_less_three_quarters` (`=FY−T1−T2−T3`). Unblocks Step 2 of `f2-revenue-parts`.

## Files to change

`domains/fundamentals/revenue_parts.py`, `domains/fundamentals/__main__.py`, `tests/fundamentals/test_revenue_parts.py`, this doc; on merge `docs/versions.md`, `docs/build-plan.md` (if listed), `docs/team-sync.md`.
