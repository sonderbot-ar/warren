# Backlog #775: a derived fourth quarter's split cut at a same-day amendment, not only at a date

Issue: https://github.com/sonderbot-ar/warren/issues/775 (from the analyst's design review of #765 item 1) · Branch `backlog-775-same-day-cut` · Version v0.10.111 when merged.

Status: In progress (dec.08.2026).

## Problem

A fourth quarter's revenue split is derived as FY − Q1 − Q2 − Q3, from one presentation: the newest moment at which the four parts are on one basis (#680, `revenue_parts.derive_q4`). Since v0.10.89 (#714 item 2) revenue parts orders the filings of one day in one case: an amendment (10-K/A, 10-Q/A) filed the same day as the one original it amends comes after it (`_tiered`, `Row.tier`, `_order`). But the presentation search still cuts at whole dates:

- `derive_q4` tries cut-offs that are a set of `filed_at` dates (`revenue_parts.py:1235`);
- `_presentation` keeps the rows `filed_at <= cutoff` (`:1185`) and refuses a presentation older than the newest recast by date (`:1189`, `_recasts` returns dates);
- `_subtract` lists the parts a later filing moved as `filed_at > cutoff` (`:1264`).

So a 10-K and its same-day 10-K/A always fall on one side of the cut together. Example: the 10-K gives the year's split on the basis of the three 10-Qs, and its same-day 10-K/A recasts the year's split (a reorganisation, a correction). By date, the only cut-off holds both filings: the year's newest view is the amendment's, the quarters are not on that basis, and no earlier cut-off exists, so the quarter is refused with `q4_recast`. By moment, the cut can fall after the 10-K and before its amendment: the original's presentation is one basis, so the quarter is derived from it and the amendment is named as a later filing that moved the year (`q4_earlier_presentation`), as a later 10-K/A filed on another day already is.

Never seen on the eight companies: no day holds a filing and its own same-day amendment in the revenue-parts store (#714 item 2: 285 filings on 285 company-days; #719 Step 3; #774 Step 4). The fix is for the rule's sake, and for a future company.

## Plan

**Step 0. This doc.**

**Step 1. Cut at (date, tier) moments.**

- A moment is `(filed_at, tier)`, the first two fields of `_order`; new helper `_moment(row)`.
- `derive_q4`: the cut-offs are the moments of the filings on the axis at or after the first moment all four parts exist, newest first.
- `_presentation`: keeps the rows at or before the cut-off moment; `_recasts` returns moments (a change's moment and the moment of the filing before it), and a presentation whose newest filing in some part is before the newest recast's moment is refused, as by date today.
- `_subtract`: `changed_later` holds the filings after the cut-off moment that moved a part.
- `AxisView.cutoff` stays the cut-off's date, so `presentation.as_of` and the note's `as_of` read as today. New `AxisView.cutoff_tier` (default 0) keeps the tier for the code; it is not output. When the cut falls between a 10-K and its same-day amendment, `as_of` is that day and `changed_later` names the amendment, filed that same day: the filing's form (10-K/A) and date say which side of the cut it is on.
- Tests (`tests/fundamentals/test_revenue_parts.py`, rows put through `_tiered` as `_rows` does): (a) a same-day 10-K/A that recasts the year's split: by date `q4_recast`; now derived from the 10-K's presentation, cut-off date that day, `changed_later` = the 10-K/A; (b) a same-day 10-K/A that repeats the 10-K's split unchanged: derived from the newest presentation, cut-off tier 1, no `changed_later`; (c) the same pair on a day with a second original (no order, both tier 0) stays one group: `q4_recast` as today.
- Exit: the three tests pass; every existing revenue-parts test passes unchanged.

**Step 2. The eight companies unchanged.**

- On the snapshot (dec.01.2026), `revenue-parts show` for every company and fiscal year (series too), as of 2026-10-30, dumps byte-identical to `main`'s. Expected, since no day holds a same-day pair; this checks the refactor.
- Exit: identical output; full suite and ruff green.

## Alternatives considered

- **Output the tier** (`presentation.as_of_tier`, or a moment string). It would tell the app exactly where the cut fell, but the case has never occurred, and `changed_later` already names the same-day amendment by form and date. Not taken; a field can be added if a company ever shows it.
- **Professor's text note** (#775's second paragraph: say "the amendment filed the same day" when a note compares two filings of one date): English or Spanish wording only, for the app. Left to the front-end team (`docs/team-sync.md` entry), no engine code.
- **Leave it**: the case is absent from the eight companies. Rejected: the rest of revenue parts and the facts layer already order a same-day pair (#714, #765); a cut that ignores the order is the one place left that can refuse a quarter for it.

## Files to change

- `domains/fundamentals/revenue_parts.py`: `_moment`, `AxisView.cutoff_tier`, `_recasts`, `_presentation`, `derive_q4`, `_subtract`.
- `tests/fundamentals/test_revenue_parts.py`: the Step 1 tests.
- On merge: `docs/versions.md`, `docs/team-sync.md`.

## Product impact

No brief question changes on the eight companies: no day holds a filing and its same-day amendment (Step 2 checks every output). No field, code or English text is added, renamed or removed. One reading changes for a future company: `presentation.changed_later` (and `q4_earlier_presentation`'s `periods`) may now name a filing whose `filed_at` equals `as_of`, a same-day amendment after the cut; until now every such filing was filed after `as_of`. The professor's suggested wording for that case ("the amendment filed the same day") is the app's to write.
