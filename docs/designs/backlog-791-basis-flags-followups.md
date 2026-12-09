# Backlog #791: the basis-flags check, three follow-ups

Status: design (dec.09.2026). Branch `backlog-791-basis-flags-followups`. Follows v0.10.115 (backlog #789, `docs/designs/backlog-789-basis-flags-check.md`).

## Problem

`python -m domains.evaluation ranges basis-flags-check` (v0.10.115) checks that the change-of-basis flags behind v0.10.114's line are point in time. The PR #790 gatekeeper left three notes:

1. **A flag's own date is the quarter's; the stored date it is compared with is the item's.** `run_ranges.basis_flag_dates` dates a flag by the newest filing behind its quarter's revenue and EBIT actuals. `basis_flags_check` raises `date_mismatch` when that is not the stored `baseline_errors.actual_filed_at` of the flag's own item. A company that files its revenue before its EBIT would get a false `date_mismatch` on every revenue flag. All eight companies file both on one day today, so no check shows it.
2. **A flag with no filing behind it** (every item of its quarter without a filing) reads `date_mismatch (own None, stored …)`, which names a wrong cause.
3. **The days rule has no property test.** The rule (each December 31 and each filing day and the day before) is argued in words and tested on hand-picked cases.

## Which date is a flag's own (item 1)

`hindsight.against_actuals` reads the year-earlier comparative, the figure a flag compares, on `filed`, the newest filing among the quarter's revenue and EBIT actuals (`hindsight.py`, `filed = max(...)`), not on the item's own filing. So a revenue flag can change the day EBIT is filed. The flag's own date is therefore rightly the quarter's, and the fault is on the other side of the comparison. The ranges read pairs the same way: an `ErrorPair`'s `filed_at` is the later of its revenue and EBIT `actual_filed_at` (`ranges.py`, `pairs`), and `known` keeps a pair only from that day.

So `date_mismatch` now compares the flag's own date with **its quarter's stored date**: the latest stored `actual_filed_at` among the rows of the same origin and period (both items, any status). For a company that files revenue first, the revenue flag's own date and the quarter's stored date are both the EBIT day, so it passes; a real disagreement between the two code paths still fails.

The cut that decides when a flag is *due* stays per item (v0.10.115, analyst suggestion 4): a revenue flag is due on the revenue's own filing day, and read that day it uses the comparative public then. If the later EBIT filing changes it, the check says so (`taken_away` or `later_only`), which is what a check is for.

## A flag with no filing (item 2)

A new kind, `no_filing`: a final flag whose own date is empty because none of its quarter's items carries a filing. It is found once, on the final day, as `undated` and `date_mismatch` are, and it is not also reported as `date_mismatch`. A flag with no stored date stays `undated` (that is checked first). The flag stays in both sides of the daily comparison, cut by its stored date, as before.

## The days rule as a property (item 3)

A Hypothesis test of `check_days`: random filing days (0 to 30, over 2018–2027) and a random final day; a fake reader whose flags on a day depend only on which filings are public by then (any function of that set, so it can change at every filing); and the property that every distinct set of flags read on some day of the checked span (January 1 of the first year to the day before the final day, or December 31 of the last year if earlier) is read on at least one checked day. A second property: every checked day is inside that span and the list is sorted with no repeats.

A flag's origin also enters on the day after its own date (`as_of < on`), not on a filing day. It cannot make a new state: a flag needs its quarter's actual, which is always filed after the origin's date. The property test models filings only and the doc says so.

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor. Exit: review recorded below.

**Step 1. The three changes, with tests** (`domains/evaluation/scaled_ranges.py`, `tests/evaluation/test_scaled_ranges.py`). `date_mismatch` against the quarter's stored date, with a test of a company that files revenue before EBIT (no difference) and one whose own date really differs (one `date_mismatch`); `no_filing` added to `DIFFERENCE_KINDS`, the docstring and the doc of #789, with a test; the Hypothesis property test. Exit: `pytest -q`, `ruff check .` and `ruff format --check .` green.

**Step 2. Real run.** On the latest snapshot, `python -m domains.evaluation ranges basis-flags-check`: the result must still be 546 checks and no difference (every company files both items on one day today, so the new comparison cannot change it). Exit: results written below.

## Alternatives considered

- **Date each flag by its own item's filings** (the other reading of the gatekeeper's note). Then `date_mismatch` would compare like with like on paper, but the date would not be the day the flag can be read: the comparative is read on the quarter's date, so a revenue flag dated by revenue alone could look settled a day before the filing that can still change it.
- **Make the due cut per quarter too.** Simpler, and both cuts agree today. Per item is the stricter test of the leak that matters (`look_ahead`), so it stays.
- **Fold `no_filing` into `undated`.** They have different causes: `undated` is a missing stored date (the scoring side), `no_filing` an empty set of filings (the flag side). One kind would hide which side to look at.

## Files to change

- `domains/evaluation/scaled_ranges.py` (`DIFFERENCE_KINDS`, `BasisDifference` docstring, `basis_flags_check`)
- `tests/evaluation/test_scaled_ranges.py`
- `docs/designs/backlog-791-basis-flags-followups.md`, `docs/designs/backlog-789-basis-flags-check.md` (one line), then `docs/versions.md`, `docs/team-sync.md` on merge

## Product impact

None: an engine-only check command. No stored row, field, code, text or number the app reads is added, renamed or removed.
