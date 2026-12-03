# Backlog #700 items 1–2: one 3-day length rule, and a rename that is reverted

Issue: https://github.com/sonderbot-ar/warren/issues/700 (review of PR #699, backlog #696, `docs/designs/backlog-696-change-follow-ups.md`) · Branch `backlog-700-length-rule` · Version v0.10.86 when merged.

Status: Done (dec.03.2026). Merged as v0.10.86 (PR #710, merge `f897340`); gatekeeper GO; CI green. Gatekeeper notes for later (#711): relabels in one filing across parts depend on name order (a name both renamed and a target there should be dropped); same-day filings are ordered by accession number.

## Problem

1. **Coca-Cola's moved quarter ends get no note (analyst).** `period_length_differs` fires when a period and the one a year earlier differ by `LENGTH_NOTE_DAYS = 7` days or more (`domains/analysis/reported.py:79`). Seven days catches a 14-week quarter and a 53-week year, but Coca-Cola closes its quarters on a Friday while its year ends on December 31, so its first and fourth quarters differ from the year earlier by up to 6 days (FY2021 Q1: 92 days against 87; the company's own release says the five extra days added about 6 points to revenue growth, [KO Q1 2021 EX-99.1](https://www.sec.gov/Archives/edgar/data/21344/000002134421000011/a2021q1earningsreleaseex-9.htm)). In the first quarter the end moves; in the fourth, the start (the year always ends on December 31). That is about 6% of a quarter, the size of a year's growth, and the student sees no warning. The same constant drives the reported figures (`reported.py:1231`), the input charts (`inputs.py:572`) and the revenue-part changes (`revenue_parts.py:1801`), so one change fixes all three.
2. **A reverted rename (gatekeeper 1 on PR #699).** `_renames` (`domains/fundamentals/revenue_parts.py:749`) turns relabels into "old name → newest name". When a company renames A to B and a later filing renames B back to A, it returns `{A: B, B: A}`: a cycle with no newest name. `_newest_names` then keeps both as filed and `_rename_clashes` sees no clash, so the year-earlier A is shown as removed and the current A as added, with no note saying why.

Item 3 of #700 (a retailer's 53rd week as a lesson example) is a student lesson, so it belongs to the front-end lesson in #698 (item 2); it is copied there and not built here.

## Plan

**Step 0. This doc.**

**Step 1. One 3-day rule** (`domains/analysis/reported.py`, `domains/analysis/inputs.py`, `domains/fundamentals/revenue_parts.py`, tests).

- `LENGTH_NOTE_DAYS = 3`. Why 3: a calendar quarter is 90 to 92 days and its year-earlier twin differs by at most 1 day (a leap-year first quarter); a calendar year by 1. A 4-4-5 or 52/53-week calendar keeps 13-week quarters (0 days) until the extra week (7). So 3 days or more (both ends counted) never fires on an ordinary calendar and catches every start or end that moved by 3 days or more. Walmart's first quarter (89 or 90 days, its year ends January 31) differs by 1. A 2-day rule would also be clean today but leaves no margin for a filer whose quarter starts a day late in its data.
- One helper, `period_length_note(days, prior_days)` in `reported.py`, returning the coded note (`Coded`: code, params, English text) or None, used by `_growth` (the reported figures) and the input charts' same-filing annual series, so the English text lives once. Its text names the days and the likely cause by size: 7 days or more "likely a 53-week year or a 14-week quarter", fewer "the period's start or end moved by a few days" (Warren sees only dates, so the cause is a likely one). Code and params (`{days, prior_days}`) do not change. The revenue-part changes keep their own dict form (`_period_length_note`, no text), on the same constant.
- Tests (`tests/analysis/test_reported.py`, `test_inputs.py`, `tests/fundamentals/test_revenue_parts.py`): the constant is 3 (the old pin of 7 in `test_the_length_rule_is_the_reported_figures_rule` is replaced on purpose, with the reason in the test); a quarter 5 days longer gets the note with its params and the moved text; 91 and 92 against 90 get none, 93 against 90 and 87 against 90 get it (the edges); a year 3 days longer on the input charts; 1, 2, 3 and 6 days on the revenue-part changes; the 53-week cases keep their note and the extra-week text.

Exit: tests green; Apple's notes unchanged in all three views.

**Step 2. Renames in date order** (`domains/fundamentals/revenue_parts.py`, tests).

- `_renames` collects each relabel with its filing (`filed_at`, accession) across all parts, sorts them oldest first, and folds them: a relabel r → n moves every name that now ends at r (and r itself) to n, and n becomes its own newest name (a name whose newest name is itself is not in the map). Two different relabels of one name in the same filing (from two parts) are no evidence and dropped, as the unique-match rule drops an ambiguous pair (analyst 2). So A → B then B → A gives `{B: A}`, and the result never holds a cycle or a chain: no newest name is itself renamed. The existing rules for one relabel stay (a unique match within rounding both ways, a zero is no evidence).
- Tests: two parts that disagree on one name's relabel in one filing give no rename; A → B in one filing and B → A in a later one gives `{B: A}`, and a change across the two years matches A with A, with no `members_change`; a Hypothesis property over random relabel sequences: no value of the map is a key; and for any set of filed names, every name that keeps its own name despite a rename is in `_rename_clashes` (the #696 agreement test, now over any map `_renames` can return).

Exit: tests green; no rename or clash changes on the eight companies (Step 3).

**Step 3. Results on the eight companies.** On the restored snapshot, `main` against this branch, as of 2026-11-30: the reported figures' revenue growth for every fiscal quarter and year of the last ten years, the input charts' same-filing annual growth, and `revenue_parts_series` for the last five years. Every new or lost `period_length_differs` and every rename change listed. Expected: Coca-Cola's moved quarters gain the note in all three views; nothing else changes; no number changes.

## Alternatives considered

- **Relative rule (a share of the period's length, say 3%).** Same result on quarters (3% of 91 is 2.7 days) and stricter on years (11 days, which would miss a 53-week year). A day count is easier to explain and already the rule's form.
- **A separate code for a moved end (`period_end_moved`).** The cause is not in the data (Warren sees only the dates), the front-end's sentence already states only the day counts (`docs/team-sync.md`, v0.10.82), and a new code means a new sentence for no new action. One code, a better English fallback.
- **Detect cycles and drop both renames.** Safe but loses a real match: after a revert the newest name is known (the later filing's), so the fold gives it.

## Files to change

- `domains/analysis/reported.py`: `LENGTH_NOTE_DAYS`, `period_length_note`, `_growth`.
- `domains/analysis/inputs.py`: the same-filing annual series uses `period_length_note`.
- `domains/fundamentals/revenue_parts.py`: `_renames`; comments that say 14-week and 53-week only.
- `tests/analysis/test_reported.py`, `tests/analysis/test_inputs.py`, `tests/fundamentals/test_revenue_parts.py`.
- `docs/team-sync.md`, `docs/versions.md` on merge.

## Product impact

Brief Q1 and Q2 (reported growth), Q5 (card C, the input charts' growth points) and the revenue-parts box (card B):

- `period_length_differs` now fires at 3 days, not 7: Coca-Cola's first and fourth quarters whose start or end moved by 3 to 6 days now carry it in the reported figures, on chart points and on revenue-part changes. The code and params are unchanged, and the Spanish sentence already states only the two day counts (v0.10.82), so it reads right; a sentence that says "la semana extra" would be wrong for these.
- The English fallback text says "the period's start or end moved by a few days" when the gap is under 7 days, and "likely a 53-week year or a 14-week quarter" at 7 or more.
- A rename that a later filing reverts now matches the old name with the newest one, with `member_renamed`, instead of showing one part removed and one added. None on the eight companies.
- Nothing added, renamed or removed; no stored number or valuation changes.

## Results

All eight companies as of 2026-11-30, on the restored snapshot of dec.01.2026, `main` against this branch (script outside the repo): the reported figures' revenue growth for every fiscal year and quarter FY2016–FY2026 (428 periods) and `revenue_parts_series` for the last five years (364 axes).

- **Three Coca-Cola quarters gain `period_length_differs`**, and nothing else changes: FY2021 Q1 (92 days against 87), FY2021 Q4 (91 against 97, the start moved) and FY2026 Q1 (93 against 87). On the revenue-part changes, FY2026 Q1 gains it on all three axes (segments, products, regions); FY2021 is outside the five years.
- **The 14 notes already given stay** (Apple FY2017, FY2018, FY2023, FY2024 and their first quarters; J&J FY2016, FY2020, FY2021 and their fourth quarters), and Apple's ten revenue-part notes too.
- **No years change**: every company's fiscal years differ by 1 day at most or by a week, so the input charts' annual growth points are unchanged.
- **No rename, clash or `members_change` note changes** on any axis; no growth value changes anywhere.

## Review notes

(Design review, dec.03.2026. Each reviewer saw only this doc and the code.)

- **Explainer**, 13 guesses. Answered in the doc: the range of Coca-Cola's moves (up to 6 days), the rule is 3 days or more, not "half a week", what `Coded` is, where `_growth` changes, where the tests live, that self-mapped names are dropped. The brief questions and the eight companies are named in `docs/product/brief.md` and `CLAUDE.md`; the results come with Step 3.
- **Analyst**, READY. A practitioner flags it: Coca-Cola discloses the five extra days itself. No misfire on the eight companies' calendars (Walmart 1 day, Apple and J&J 0 or 7, calendar filers 1 at most). Taken: the text says "start or end" (the fourth quarter's start moves, not its end); a same-filing conflict between parts is dropped, with a test.
- **Professor**, GO. The 3-day line is a practical threshold, not a standard, and separates the calendar classes cleanly. Taken: "start or end"; "likely" before the extra-week cause. Idea for the #698 lesson (front-end): a days-adjusted growth illustration with Coca-Cola's own "6-point benefit".
