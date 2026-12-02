# Backlog #683: each revenue part's change against a year earlier

Issue: https://github.com/sonderbot-ar/warren/issues/683 (front-end request) · Branch `backlog-683-member-changes` · Version v0.10.81 when merged.

Status: In progress (dec.02.2026).

## Problem

v0.10.76 (#472) splits revenue by segment, product and region for any quarter or year, point in time (`domains/fundamentals/revenue_parts.py`). The owner asked (nov.19.2026, `docs/product/owner-notes.md`) that a cell's chart show the drivers behind its movements. Card B's revenue-parts box can show the parts, but saying *which part moved the total* needs each part's change, and the app computes no number (Decision 9, standing rule). The front-end asks (#683): for each member, its change against the same fiscal quarter a year earlier (or the year before, for a fiscal year), in money, in percent, and its share of the axis total's change, with a code when a value is missing or the member set changed.

## Plan

**Step 0. This doc.**

**Step 1. The change, in `revenue_parts` and `revenue_parts_series`** (`revenue_parts.py`, `financial_math.py`, tests).

1. **The period compared.** Same fiscal period, previous fiscal year (FY2025Q2 against FY2024Q2; FY2025 against FY2024), Warren's own labels. Read exactly as the period itself is read, as of the same `as_of`: the newest filing reporting it, the same axis rules, a derived Q4 derived the same way. So after a reorganisation the year-earlier figure is the recast one whenever the company refiled it before `as_of` (most do, in the comparative column of the current filing), and the call says whether both splits come from one filing (`same_filing`). In a series, the year before the first year shown is read for the comparison only and not returned.
2. **Each axis gains `change`**: `previous_period`, `previous_period_end`, `previous_filing` (as `filing`; `null` for a derived quarter), `same_filing` (both splits from one filing), `previous_total`, `total_change` (total − previous total), `total_growth` (fraction, `null` unless the previous total is positive), `added` and `removed` (members in one period only), `removed_members` (`[{member, previous_value}]`, so the total's change is fully accounted for), and `notes`. `change` is `null` when the period has no year-earlier period in Warren (`no_previous_period` goes in the axis notes) or that period has no split on the axis (`no_previous_axis`).
3. **Each member gains `change`**: `previous_value`, `amount` (value − previous value), `growth` (amount ÷ previous value, fraction), `contribution` (amount ÷ previous total: the points of the total's growth this member explains; the members of a split that adds up in both periods sum to `total_growth`), `share_of_change` (amount ÷ total change), and `notes` (codes). `change` is `null` for a member the axis reports only now (`added`).
4. **Codes, never a made-up number.** `previous_not_positive` (growth `null`: no growth over a zero or negative base), `previous_total_not_positive` (contribution `null`), `total_change_within_rounding` (share `null` when the total moved less than the two totals' rounding allowance: half a unit each, four for a derived total, as the split rules use; a share of a change that may be rounding is noise), `no_previous_total` (no total in one of the filings). On the axis: `members_change` when `added` or `removed` is not empty (shares then do not cover the whole change), `subtotal_in_split` is not needed: a confirmed subtotal keeps its `change` and the app leaves it out of the sum as it does today.
5. **The arithmetic** goes through `financial_math`: `difference`, `growth`, `growth_contribution`, and a new `share_of_change(part_change, total_change)` (raises on zero). Adding and subtracting filed figures stays the only arithmetic in `revenue_parts.py`.

Tests: a two-year fixture where the split adds up in both years: amounts, growths, contributions summing to the total's growth, shares summing to 1; a member new this year (`change` null, `added`, `members_change`), one removed (`removed_members`); a previous value of zero (`previous_not_positive`); a total that moved within rounding (`total_change_within_rounding`); the first year in Warren (`no_previous_period`); a previous year without the axis (`no_previous_axis`); point in time (a recast of the previous year filed after `as_of` is not used, and once filed `same_filing` turns true); the series reads the year before its first year and does not return it; Hypothesis on `share_of_change` and on the contributions adding to total growth.

Exit: on the eight companies, last five fiscal years as of 2026-11-30, every axis that adds up in both periods with no member change has contributions that sum to `total_growth` within rounding, and the Results list how many member-periods have each code.

**Step 2. Results on the eight companies, review notes, docs.**

## Alternatives considered

- **Previous quarter instead of a year earlier.** Most of the eight companies are seasonal (Walmart's Q4, Apple's December quarter), so a sequential change mostly measures the season. The issue asks for a year earlier; that is how filers discuss segment results (MD&A).
- **Share of change only.** It explodes when the total barely moves (a member up 100M while the total moves 5M is a share of 20). `contribution` (change ÷ previous total, points of growth) is the measure analysts use for "what drove growth" and is always bounded by the parts; both are given, and the share is refused only inside rounding.
- **Compute in the app.** Against the standing rule: the app computes no number.
- **Compare the first-reported year-earlier figures** (the split as filed a year ago). It mixes bases after a reorganisation; the newest presentation as of the date is the like-for-like one, and `same_filing` says when it is the same table.

## Files to change

`domains/fundamentals/revenue_parts.py`, `domains/analysis/financial_math.py`, `tests/fundamentals/test_revenue_parts.py`, `tests/analysis/` (the new function), `docs/team-sync.md`, `docs/versions.md`.

## Product impact

Serves brief Q5 (what moved revenue): card C can name the member that explains most of the change, in points of growth, with its source filings. **Adds** `change` on every axis and member of `revenue_parts` and `revenue_parts_series(...).periods[]`, and the codes above. Nothing renamed or removed; no stored number changes. The app should show `contribution` as "puntos de crecimiento" and `share_of_change` only beside it, and say when `same_filing` is false that the year-earlier split comes from another report.
