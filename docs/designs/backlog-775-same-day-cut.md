# Backlog #775: should a derived fourth quarter's split be cut at a same-day amendment?

Issue: https://github.com/sonderbot-ar/warren/issues/775 (from the analyst's design review of #765 item 1) · Branch `backlog-775-same-day-cut` · Version v0.10.111 when merged.

Status: Done (dec.08.2026). Merged as v0.10.111 (PR #780); gatekeeper GO; CI green. Decision after design review: **no**, the cut stays at whole dates; the refusal it gives is pinned by tests.

## Problem

A fourth quarter's revenue split is derived as FY − Q1 − Q2 − Q3, from one presentation: the newest cut-off at which the four parts are on one basis (#680, `revenue_parts.derive_q4`). Since v0.10.89 (#714 item 2) revenue parts orders the filings of one day in one case: an amendment (10-K/A, 10-Q/A) filed the same day as the one original it amends comes after it (`_tiered`, `Row.tier`, `_order`). The presentation search still cuts at whole dates (`derive_q4`'s cut-offs are a set of `filed_at` dates; `_presentation` keeps rows `filed_at <= cutoff`; `_subtract` lists later movers as `filed_at > cutoff`), so a 10-K and its same-day 10-K/A always fall on one side of the cut together. The issue proposed cutting at `(filed_at, tier)` moments, as the facts layer orders figures since #765.

Never seen on the eight companies: no day holds a filing and its own same-day amendment in the revenue-parts store (#714 item 2: 285 filings on 285 company-days; #719 Step 3; #774 Step 4).

## First plan (withdrawn)

Cut at moments: when a same-day 10-K/A moves the year's split, derive the quarter from the original 10-K's presentation (on the quarters' basis) and name the amendment in `changed_later` / `q4_earlier_presentation`, instead of refusing with `q4_recast`.

## Why it was withdrawn (analyst, design review)

1. **No date ever saw the original alone.** Warren keeps filing dates, not times, and every query is cut at a date. `q4_earlier_presentation` is honest for a 10-K/A filed on a later day, because on the days between, the original *was* the company's latest word. For a same-day pair it never was: by the end of that day the amendment restates each item it amends (Exchange Act Rule 12b-15). Cutting between them would build a number from figures the company replaced the day it filed them.
2. **A same-day amendment that moves segment values is a correction, not a reorganisation.** A change of segments is recast in the 10-K itself, with its earlier periods (ASC 280-10-50-34); it does not arrive hours later as a 10-K/A. A correction that agrees with the three 10-Qs may only mean the 10-Qs carried the same error, so agreeing with them is no evidence the original is right.
3. **The safety net would catch only half.** A correction that changes the year's total is caught (`total_not_warren_revenue`, since the facts layer reads the amendment's total, #719). One that moves money between segments and keeps the total would be shown as a valid split with only a note that reads like a later restatement.

So the existing behaviour is the right one: the year's split is the amendment's (`_order` already reads it as newest), the quarters are not on its basis, and the quarter is refused with `q4_recast`. The order (tier) still matters inside a day, for which filing is newest; it just never becomes a cut-off.

## Plan

**Step 0. This doc.**

**Step 1. Pin the behaviour and say why in the code.**

- `derive_q4`'s docstring says why its cut-offs are dates, not moments, with the rule and #775.
- Tests (`tests/fundamentals/test_revenue_parts.py`, rows put through `_tiered` as `_rows` does): (a) a same-day 10-K/A that moves the year's split between segments with the total unchanged (A 100 → 90, B 60 → 70): the amendment is tier 1 and the quarter is refused, `q4_recast`, never derived from the 10-K; (b) a same-day 10-K/A that repeats the 10-K's split: derived from the newest presentation, the amendment as its filing, nothing in `changed_later`; (c) the same amendment filed the next day: no tier, the 10-K's presentation is derived (A 25M, B 20M, cut-off the 10-K's date) and the 10-K/A is named in `changed_later`, the contrast with (a).
- Exit: the three tests pass on `main`'s code and test (a) fails if the cut moves to moments (checked by hand on a scratch change, not committed).

## Alternatives considered

- **Cut at moments** (the issue's fix): withdrawn, above.
- **A specific refusal code, `q4_amended_same_day`** (analyst's idea): it would tell a student the year was corrected the same day, which `q4_recast` does not say. Not taken now: the case has never occurred on the eight companies, and a new code needs Spanish in the app. Recorded here; worth doing if a company ever shows it.
- **Professor's text note** (#775's second paragraph, "the amendment filed the same day" in notes that compare two filings of one date): English or Spanish wording only, for the app; left to the front-end team.

## Files to change

- `domains/fundamentals/revenue_parts.py`: `derive_q4`'s docstring only.
- `tests/fundamentals/test_revenue_parts.py`: the Step 1 tests.
- On merge: `docs/versions.md`, `docs/team-sync.md`.

## Product impact

None. No code path, output, field, code or English text changes; no brief question is served, changed or broken; no stored number changes. A same-day correction of a year's segments keeps giving `q4_recast` for its fourth quarter.

## Design review (dec.08.2026)

- **Analyst: NO-GO on the first plan**, three blockers (above), all taken: the plan is now to keep the date cut and pin it. Ideas: a `q4_amended_same_day` code (an alternative, not taken now); test (a) rewritten as a must-refuse case with the total unchanged, test (b) kept as a regression guard.
- **Explainer**: two blockers (the signatures and the `_history` rows of the moment cut) and seven ideas, all about the withdrawn moment plan; moot now. Idea 9 (how Step 2's byte comparison runs) is moot too: no code path changes, so the eight companies' output cannot.
- Professor not run: no method changes; the rule followed (Rule 12b-15, ASC 280-10-50-34) is the analyst's citation. Product lead not asked: *Product impact* is none.

## PR review (dec.08.2026)

- **Gatekeeper: GO.** Ruff clean, 725 fundamentals tests pass; in a scratch worktree, a moment cut in `_presentation`, `derive_q4` and `_subtract` makes test (a) fail and nothing else. Ideas, not taken (no blocker, and each would only restate what the test's figures already show): check the 10-K-alone view directly in test (a); assert the amendment's total equals the 10-K's (160, visible in the fixture: A+B is 160 in both). Status line updated here.
