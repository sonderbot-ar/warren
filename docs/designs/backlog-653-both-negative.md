# Backlog #653 item 1: the nested-period check compares two negative figures by size

Issue: https://github.com/sonderbot-ar/warren/issues/653 (from the analyst's review of `docs/designs/backlog-649-quarter-over-year.md`) · Branch `backlog-653-both-negative` · Version v0.10.71 when merged.

Status: In progress (nov.30.2026).

## Problem

The nested-period check (v0.10.66, `domains/fundamentals/nested_periods.py`) lists every pair of figures one filing gives where a shorter period (a quarter, a half year, nine months) is larger than a longer period it sits in, on twelve items that cannot be negative. It skips a pair when either figure is negative, leaving those to the sign-flip check (backlog #280).

That skip is too wide. When a filing enters an item with its sign flipped throughout (Caterpillar's 10-Q/A 0000018230-09-000331 gives cost of goods sold as −10,036M for Q2 2008 and −18,645M for the half year), both sides are negative, and the pair still says something about periods: the quarter's figure must not be further from zero than the half year's. Today such a filing drops out of the check entirely. Nothing is hidden on today's data (the Caterpillar pairs nest correctly by size), but the next flipped filing with a mis-dated figure would be missed.

Items 2 and 3 of #653 (citing Regulation S-X 10-01(c)(2) and S-K Item 302(a); checking the tags against XBRL US's non-negative list) need ecfr.gov and xbrl.us, which the cloud runs cannot reach; they stay open on the issue.

## Plan

**Step 0. This doc.**

**Step 1. Compare two negative figures by size.**

- `nested_period_clashes` compares a pair when both figures are on the same side of zero: both zero or above (as today), or both below zero (new). It flags the pair when the shorter's absolute value is larger than the longer's. A pair with one figure below zero and the other zero or above is still skipped: that is a sign question, not a period one (#280).
- `NestedClash` gains `both_negative` (both figures below zero). `multiple` is unchanged (the ratio of two negatives is positive and reads the same).
- The quality report line says "larger in size than" and adds "both negative as filed" for such a pair; the section's intro says two negative figures are compared by size and a mixed pair is left to the sign check. Figures print with their sign as filed.
- Reading rules: `nested_periods.py` sits in the rules' import closure (through `quality.py`), so the fingerprint moves; a row under version 17 says no run calls the check.
- Tests (`tests/fundamentals/test_nested_periods.py`): one negative side (either way, and negative against zero) not compared; two negatives that nest by size (the Caterpillar shape) not found, and equal in size not found; two negatives with the shorter larger in size found, `both_negative` true, multiple 1.2; a positive clash has `both_negative` false; the report line for a negative pair.
- Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green.

**Step 2. Real data.** On the restored snapshot: the check for all eight companies as of the latest ended day; count the pairs now compared that were skipped before, and list any new clash. `reproduce --all` to the cent.

## Alternatives considered

- **Compare every pair by absolute value, mixed signs too.** A mixed pair (Q2 −5M inside H1 +20M) is a sign question; comparing sizes would flag or clear it for the wrong reason. Left to #280.
- **Flip the filing's signs first.** Needs a rule for which filings are "flipped"; comparing by size where both sides agree in sign gets the same answer without one.

## Product impact

None. The check prints in the fundamentals quality report, which the app does not read; no run, note, output, code or text the app reads is added, renamed or removed. Brief questions (`docs/product/brief.md`) served indirectly as in #649: Q1, Q2, Q3, Q4, Q5 and Q7–Q9 rest on figures under the right period.

## Files to change

`domains/fundamentals/nested_periods.py`, `domains/fundamentals/quality.py`, `tests/fundamentals/test_nested_periods.py`, `domains/analysis/reading_rules.md`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.
