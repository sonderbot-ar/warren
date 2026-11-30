# Backlog #653 item 1: the nested-period check compares two negative figures by size

Issue: https://github.com/sonderbot-ar/warren/issues/653 (from the analyst's review of `docs/designs/backlog-649-quarter-over-year.md`) · Branch `backlog-653-both-negative` · Version v0.10.71 when merged.

Status: Done (nov.30.2026). Merged as v0.10.71 (PR #667, merge `c4e6a83`); gatekeeper GO, CI green. Items 2 and 3 of #653 stay open (they need ecfr.gov and xbrl.us).

## Problem

The nested-period check (v0.10.66, `domains/fundamentals/nested_periods.py`) lists every pair of figures one filing gives where a shorter period (a quarter, a half year, nine months) is larger than a longer period it sits in, on twelve items that cannot be negative. It skips a pair when either figure is negative, leaving those to the sign-flip check (backlog #280).

That skip is too wide. When a filing enters an item with its sign flipped throughout (Caterpillar's 10-Q/A 0000018230-09-000331 gives cost of goods sold as −10,036M for Q2 2008 and −18,645M for the half year), both sides are negative, and the pair still says something about periods: the quarter's figure must not be further from zero than the half year's. Today such a filing drops out of the check entirely. Nothing is hidden on today's data (the Caterpillar pairs nest correctly by size), but the next flipped filing with a mis-dated figure would be missed.

Items 2 and 3 of #653 (citing Regulation S-X 10-01(c)(2) and S-K Item 302(a); checking the tags against XBRL US's non-negative list) need ecfr.gov and xbrl.us, which the cloud runs cannot reach; they stay open on the issue.

## Plan

**Step 0. This doc.**

**Step 1. Compare two negative figures by size.**

- `nested_period_clashes` compares a pair when both figures are on the same side of zero: both zero or above (as today), or both below zero (new). It flags the pair when the shorter's absolute value is larger than the longer's. A pair with one figure below zero and the other zero or above is still skipped: that is a sign question, not a period one. The sign-flip check (#280) compares versions of one period across filings, so it catches such a pair only when another filing gives the same period (analyst).
- `NestedClash` gains `both_negative` (both figures below zero). `multiple` is unchanged (the ratio of two negatives is positive and reads the same).
- The quality report line says "larger in size than" and adds "both negative as filed" for such a pair, e.g. "-300M for 2011-07-01 to 2011-09-30 (FY2011 Q3), larger in size than -250M for 2011-01-01 to 2011-09-30 (FY2011 M9) (1.20 times it, both negative as filed)"; the section's intro says two negative figures are compared by size and a mixed pair is left to the sign check. Figures print with their sign as filed; the full-dollar print when both round to the same millions applies unchanged (it compares the printed millions, sign included).
- Reading rules: `nested_periods.py` sits in the rules' import closure (through `quality.py`), so the fingerprint moves; a row under version 17 says no run calls the check.
- Tests (`tests/fundamentals/test_nested_periods.py`): one negative side (either way, and negative against zero) not compared; two negatives that nest by size (the Caterpillar shape) not found, and equal in size not found; two negatives with the shorter larger in size found, `both_negative` true, multiple 1.2; a positive clash has `both_negative` false; the report line for a negative pair.
- Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green.

**Step 2. Real data.** On the restored snapshot: the check for the eight Phase 1 companies (`universe.csv`) as of 2026-11-29, the latest ended day; count the pairs now compared that were skipped before, and list any new clash (a new clash is read in its filing and described here; it changes nothing). Exit: `reproduce --all` to the cent.

## Results (Step 2, nov.30.2026)

On the restored snapshot `warren-20261129T153808Z`, as of 2026-11-29:

- Same-filing nested pairs on the twelve items with both figures negative: 2, both Caterpillar's flipped 10-Q/A 0000018230-09-000331 (cost of goods sold, Q2 2008 inside the half year). Both nest by size, so neither is a clash. Mixed-sign pairs: 0.
- Clashes, every company: none, as before. The change guards the next flipped filing; it finds nothing today.
- `reproduce --all`: 2764 of 2764 runs reproduce to the cent. No data was added, so no new snapshot.
- Reading rules: the fingerprint moves to `68338625801c` (computed by `python -m domains.analysis.reading_rules`), logged under version 17 because no run calls the check.

## Design review (nov.30.2026)

- **Explainer.** No blockers. Taken: Step 2's date, companies and exit criterion; the expected report line; how the full-dollar print treats negatives; the docstring's "further below zero" made "absolute value" like the doc.
- **Analyst, GO.** Re-ran the pairs on the snapshot: 4 negative facts on the twelve items, all Caterpillar's flipped 10-Q/A; 2 both-negative pairs (Q2 2008 in H1 2008, Q2 2009 in H1 2009), neither a clash; 0 mixed pairs. Taken: the hand-off to #280 reworded (it only sees a mixed pair when another filing gives the same period; Caterpillar's Q2 2008 −10,036M has no other version); "flipped sign" qualified for the two net tags (`InterestPaidNet`, `DepreciationAmortizationAndAccretionNet`), where two negatives need not be a flip, in the docstring and the report's intro. The report line itself says "both negative as filed", which is true either way.
- **Professor.** Not run: the open professor items on #653 (2 and 3) need ecfr.gov and xbrl.us and stay on the issue; this step adds no method beyond the absolute-value comparison.

## Alternatives considered

- **Compare every pair by absolute value, mixed signs too.** A mixed pair (Q2 −5M inside H1 +20M) is a sign question; comparing sizes would flag or clear it for the wrong reason. Left to #280.
- **Flip the filing's signs first.** Needs a rule for which filings are "flipped"; comparing by size where both sides agree in sign gets the same answer without one.

## Product impact

None. The check prints in the fundamentals quality report, which the app does not read; no run, note, output, code or text the app reads is added, renamed or removed. Brief questions (`docs/product/brief.md`) served indirectly as in #649: Q1, Q2, Q3, Q4, Q5 and Q7–Q9 rest on figures under the right period.

## Files to change

`domains/fundamentals/nested_periods.py`, `domains/fundamentals/quality.py`, `tests/fundamentals/test_nested_periods.py`, `domains/analysis/reading_rules.md`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.
