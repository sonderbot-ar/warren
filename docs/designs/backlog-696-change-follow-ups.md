# Backlog #696: revenue part changes, follow-ups

Follow-ups from the review of PR #695 (backlog #683, `docs/designs/backlog-683-member-changes.md`). Each revenue part is compared with the same fiscal period a year earlier since v0.10.81. The review left five items; none blocks the front-end's revenue-parts box.

## Problem

1. **Periods of different lengths (analyst 2).** Apple's FY2023 Q1 had 14 weeks against 13 a year earlier, and its FY2023 had 53 weeks against 52. Growth over a longer period is partly the extra week, and nothing said so. The stored SEC rows (FSN) carry no period start, but Warren's own revenue facts do.
2. **Two names mapping to one (gatekeeper 1).** `_newest_names` keeps the filed names when two would share a newest name (or the old name is filed beside the new one), so no rename applies there. Only `members_change` showed the result, with no reason.
3. **Test tolerance (gatekeeper 3).** `test_shares_of_change_and_contributions_add_up_to_the_totals` (`tests/analysis/test_financial_math_properties.py`) used an absolute 1e-6 with parts up to 1e9: too loose for ordinary parts, and with no stated reason for the extreme ones.
4. **A worked example for the student lesson (professor 5).**
5. **App note (gatekeeper 2).** `same_filing` is `null` when either side is a derived quarter: read as "not one table".

## Plan

**Step 0. Each period's start and length.** `Period` gains `period_start` (from Warren's revenue fact, `None` when unknown) and `days` (both ends counted). `revenue_parts` and each period of `revenue_parts_series` gain `period_start` and `days` beside `period_end`. Tests: a period without a start gives `null` for both.

**Step 1. `period_length_differs`.** On every axis that has a `change`, the reported figures' note (`domains/analysis/reported.py`, v0.9.x; also on the input charts, `inputs.py`) with the same rule and params: `{code: period_length_differs, params: {days, prior_days}}` when the two periods' lengths differ by `LENGTH_NOTE_DAYS` (7) or more, so one quarter gets the same note in every view (analyst, design review). The change figures are still given, as reported: the note says how to read them. `days` is `period_end − period_start + 1`; the start comes from Warren's revenue fact as known on the date (`warren_periods` → `get_facts(as_of)`). The axis `change` also gains `previous_period_start` and `previous_days`, so the app can tell "same length" from "length unknown" (`null`) and show both ends of the year-earlier period (front-end lead). Tests: a 371-day year against 364 notes; 6 days longer does not; 7 longer or shorter does; no start, no note and `null` lengths. Exit: the eight companies' notes are listed (Results).

**Step 2. `rename_clash`.** On the axis `change`, one note per newest name that two or more filed names in one period map to: `{code: rename_clash, params: {newest, members (the filed names, sorted), side: "current"|"previous"}}`. It names exactly the renames `_newest_names` could not apply. Tests: two old names renamed to one; an old name filed beside its newest (both sides); no note when every rename applies; a unit test that the names in a clash are exactly those `_newest_names` leaves under their own name despite a rename.

**Step 3. The property test's tolerance.** The allowance becomes relative to the parts' size over the divisor (`size = Σ max(|before|, |after|)` over the parts; `size / |change|` for shares, `size / before` for contributions; the ratio at least 1): `64·eps` per unit. Recursive summation of n terms errs by at most about (n − 1)·u·Σ|x| (Higham 2002, ch. 4, u = eps/2); over 8 parts the differences, the period sums and the sum of the shares give about 30u per unit, so 64·eps = 128u is about four times the bound (professor, design review). Ordinary parts get about 1e-14 instead of 1e-6, so the test is stricter where it matters; the extreme draws (parts near 1e9, a change just over 1) get the allowance floating point really needs. Checked on 20,000 Hypothesis draws (no stored database).

**Step 4 (items 4 and 5).** No engine code, so no tests; exit: the example is in this doc and the note is in the team-sync entry. The worked example below is for the version's lesson and the front-end's student lesson; item 5 is in the team-sync entry for the app.

## Worked example (item 4)

Three segments, one year to the next, in millions:

| Segment | Year 1 | Year 2 | Change | Growth | Contribution (points) | Share of change |
|---|---|---|---|---|---|---|
| A | 50 | 60 | +10 | 20% | 10 | 100% |
| B | 30 | 33 | +3 | 10% | 3 | 30% |
| C | 20 | 17 | −3 | −15% | −3 | −30% |
| Total | 100 | 110 | +10 | 10% | 10 | 100% |

Contributions add up to the total's growth (10 + 3 − 3 = 10 points), and shares to 100%. When the total barely moves, shares explode: if Year 2 were 60, 30 and 10.5 (total 100.5, a change of 0.5), A's +10 would be 2,000% of the change and C's −9.5 would be −1,900%. Warren gives no shares when the total moves within rounding (`total_change_within_rounding`) and flags parts that move against the total (`offsetting_changes`). Every figure is as reported, not organic: a currency swing or an acquisition (Microsoft after buying Activision, brief Q10) sits inside a part's growth, and a 53-week year inside every part's.

## Alternatives considered

- **Scale growth to equal lengths** (multiply by 364/371). Rejected: Warren reports what companies filed, and a pro-rated week is not a reported figure; analysts quote the extra week as a note, as Apple's own 10-K does.
- **Withhold the change when lengths differ.** Rejected: the change is real and reported; a note is enough.
- **Read the start from the FSN rows.** They carry none; the facts layer already has it, point-in-time with the period it belongs to.
- **Pick one of two clashing names as the newest.** Rejected: which one carried the value is unknown; keeping both as filed and saying so is honest.

## Files to change

- `domains/fundamentals/revenue_parts.py`: `Period.period_start`, `Period.days`, `warren_periods`, `_period_dict`, `_rename_clashes`, `add_changes`, `_period_length_note`, `_with_changes`, `CHANGE_NOTE_CODES`.
- `tests/fundamentals/test_revenue_parts.py`, `tests/analysis/test_financial_math_properties.py`.

## Product impact

Serves brief Q5 (card C, what moved revenue). **Adds** `period_start` and `days` to every period of `revenue_parts` and `revenue_parts_series`, `previous_period_start` and `previous_days` to every axis `change`, and two change notes on the axis `change`: `period_length_differs` `{days, prior_days}` and `rename_clash` `{newest, members, side}`. `period_length_differs` is the code the app already translates for the reported figures (team-sync v0.10.13), with the same params, so its Spanish sentence applies; it should state the two day counts only, longer or shorter by sign, never "la semana extra" (front-end lead). `rename_clash` needs a Spanish sentence. The lesson must still say every change is as reported, not organic (brief Q10, Microsoft after Activision): nothing here marks a scope change. Nothing renamed or removed; no number changes.

## Results

Real database (snapshot of dec.01.2026), every company, five years as of 2026-11-30:

- `period_length_differs`: Apple FY2023 (371 days against 364) and FY2023 Q1 (98 against 91); Apple FY2024 and FY2024 Q1 the other way round (364 against 371, 91 against 98). No other company in these five years. Back to 2007 (analyst): Apple 2012, 2017, 2023; J&J 2009, 2015, 2020 (Q4 and the year). Coca-Cola's Friday quarter ends move a quarter by up to 6 days (FY2026 Q1, 93 against 87) and get no note, as in the reported figures.
- `rename_clash`: none on the eight companies today.
- Every period has a start: no `null` lengths.

## Review notes

Design review dec.02.2026 (explainer, analyst, professor, front-end lead).

- **Analyst, blocker (accepted).** `period_length_differs` already existed in the reported figures and input charts with `prior_days` and a 7-day rule (`reported.py:79`, `:1231`; `inputs.py:571`); the first draft used `previous_days` and 3 days, so one Coca-Cola quarter would have had the note in one view and not another. Now the same constant (`LENGTH_NOTE_DAYS`, imported), rule and params. The analyst preferred 3 days for every view (6 days is about 7% of a quarter); that changes the reported figures and input charts too, so it is backlog, not this PR.
- **Analyst and professor (accepted).** The first draft's reason for 3 days ("a 52/53-week calendar moves an end by up to 3 days") was wrong: such calendars differ by 0 or 7 days; the drift is Coca-Cola's Friday quarter ends in a December-31 year. Gone with the 7-day rule.
- **Front-end lead (accepted).** No "semana extra" in the Spanish; `previous_period_start` and `previous_days` added; the Q10 claim dropped.
- **Professor (accepted).** Higham's bound cited in the test's docstring with the 30u derivation. Pro-rating rejected, as companies report the 53rd week as a measured amount (Five Below, BJ's fiscal 2023), not 364/371.
- **Explainer (accepted where it mattered).** `days` formula, point-in-time start, the tolerance formula and Step 4's exit are now written out. The worked example's formulas are in `financial_math` (`growth_contribution`, `share_of_change`) and the v0.10.81 design doc.
