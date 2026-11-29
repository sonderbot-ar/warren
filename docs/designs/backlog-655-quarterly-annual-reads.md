# Backlog #655: the quarterly-annual rule in the reads outside the facts layer

Issue: https://github.com/sonderbot-ar/warren/issues/655 (from the design review of #648 and the PR #656 gatekeeper) · Branch `backlog-655-quarterly-annual-reads` · Version v0.10.68 when merged.

Status: In progress (nov.29.2026).

## Problem

Since #648 (v0.10.67) the facts layer leaves out a fiscal-year flow figure (an `FY` duration) that a 10-Q or 10-Q/A gives (`facts.is_quarterly_annual`, applied in `_rows_by_period`). Interim statements give the quarter, the year to date and their comparatives (Regulation S-X Rule 10-01(c)); a year's flow figure is filed in the 10-K. The review found four loose ends:

1. **Three reads go to `financial_facts` directly and don't get the rule.** None computes a value, but each could see a 10-Q year:
   - `domains/evaluation/past_events.py`, `fundamentals_freshness`: the newest quarter with revenue in the copy counts a `FY` revenue row from any 10-Q or 10-K, so a 10-Q year would mark the year's fourth quarter as reported.
   - `domains/evaluation/harness.py`, `guard_control_date`: a control case must sit 45 days after a fiscal quarter end, found from any filed duration ending that day labelled Q1, Q2, Q3 or FY, from any form. A 10-Q year on wrong dates could make a day count as a quarter end.
   - `domains/fundamentals/quality.py`, `_filing_link`: the EDGAR folder a gap links to, the first 10-K or 10-Q with a fact on the gap's fiscal year and period; for an `FY` gap that can be a 10-Q's year.
2. **Labels can change without a code change.** `fiscal_period` is rewritten on every re-ingest (`ingest.py`, `DO UPDATE SET fiscal_year, fiscal_period`), so a calendar relabel can move a row into or out of the rule while the reading-rules fingerprint (code only) stays the same. No test says what happens to a 10-Q twelve-month fact whose end Warren cannot place (`fiscal_period` NULL).
3. **A 10-Q/A test checks one read only** (PR #656 gatekeeper): `test_a_10q_amendment_is_left_out_too` checks the `latest` annual read, not the quarterly and as-filed reads the 10-Q case checks.
4. **Lesson idea (professor):** cite how common XBRL context errors are (Debreceny et al. 2010; Du, Vasarhelyi and Zheng 2013), once checked.

On the snapshot of nov.28.2026 one row meets the rule, Caterpillar's 15M FY2010 amortization in its Q1 2011 10-Q, and none of the three reads looks at amortization. So no answer changes today; this closes the gap before a row that matters arrives.

## Plan

**Step 0. This doc.**

**Step 1. One condition, in SQL and in Python.** In `domains/fundamentals/facts.py`, beside `is_quarterly_annual`:

- `not_quarterly_annual_sql(alias="")`: the SQL condition true for every row `is_quarterly_annual` would keep, for reads that go to `financial_facts` directly: `NOT (form IN ('10-Q', '10-Q/A') AND fiscal_period IS 'FY' AND period_start IS NOT NULL)`. `IS 'FY'` rather than `= 'FY'`, so a row with no label is kept, not dropped by a NULL (the Python rule keeps it too). `form` is `NOT NULL` by schema.
- Tests (`tests/fundamentals/test_quarterly_annual_reads.py`): on every combination of the four forms, labels FY, Q1, Q4, H1 and NULL, and a duration or an instant, the SQL condition keeps exactly the rows the Python rule keeps, with and without a table alias.
- The fingerprint changes (a new function no run calls): a row under version 17 in `reading_rules.md`.
- Exit: the parity test passes; every existing test passes.

**Step 2. The three reads.**

- `fundamentals_freshness`: add the condition, so a 10-Q year never counts as the newest quarter with revenue. Test: a 10-Q `FY` revenue row on the fixture, filed after the last real filing, for a later year than any 10-K gives, leaves `last_quarter` where it was; a 10-K's year still counts.
- `guard_control_date`: add the condition. Test: a control dated 45 days after a day that only a 10-Q year ends on is refused; the same day from a 10-K year passes.
- `_filing_link`: add the condition. Test: when a 10-Q year was filed before the 10-K for the same fiscal year (a fixture that only exists to show the order), the link points at the 10-K.
- The two audits that read 10-Q years on purpose, `misdating.py` (a 10-Q that repeats last year's total is a candidate, #623) and `nested_periods.py` (pairs inside one filing, #649), and `quarterly_annuals.py` (which lists them, #646), each get a comment saying why they keep them.
- Exit: the three tests pass; the real snapshot gives the same freshness lines for all eight companies on a sample of dates, every control case still passes its guard, and the quality report's gap links are unchanged.

**Step 3. Labels and the amendment.** In `tests/fundamentals/test_quarterly_annual_out.py`:

- A 10-Q twelve-month fact whose end Warren cannot place (`fiscal_year` and `fiscal_period` NULL) is kept by the rule (nothing says it is a year): it is not in `skipped_quarterly_annuals`, the annual and quarterly reads never see it (they read by label), and the as-filed read lists it as a period of its own. When a re-ingest labels it `FY`, the same row is left out of every read and listed as skipped, with no code change. The rule's comment in `facts.py` says so.
- The 10-Q/A test checks the annual, quarterly and as-filed reads in both modes, like the 10-Q test.
- Exit: the tests pass; the rule's comment states the label dependency.

**Step 4. Real data and review.** Restore the snapshot, run the Step 2 checks, `reproduce --all`, then the gatekeeper on the PR.

## Alternatives considered

- **Route the three reads through `get_facts`.** They need a label count, a date match and a filing link, not values; the facts layer would load every row and its selection rules to answer a yes or no. A shared SQL condition with a parity test keeps one rule at a fraction of the cost.
- **Leave a comment instead of the condition** (the issue allows either). A comment does not stop a future 10-Q year on a real date from marking a quarter reported or passing a control; the condition costs one line each.
- **Store the rule as a column at ingest.** It would freeze the label at ingest time, which is the opposite of what item 2 asks: the rule should follow the label as re-ingests rewrite it.

## Product impact

None for the brief's questions: no run, number or code changes. The freshness line of a past-events answer (brief Q12) and the quality report's gap links can only change on a row that does not exist today.

## Files to change

- `domains/fundamentals/facts.py`: `not_quarterly_annual_sql`, comment on labels.
- `domains/evaluation/past_events.py`, `domains/evaluation/harness.py`, `domains/fundamentals/quality.py`: the condition.
- `domains/fundamentals/misdating.py`, `domains/fundamentals/nested_periods.py`, `domains/fundamentals/quarterly_annuals.py`: comments.
- `domains/analysis/reading_rules.md`: a row under version 17.
- `tests/fundamentals/test_quarterly_annual_reads.py` (new), `tests/fundamentals/test_quarterly_annual_out.py`.
- `docs/versions.md`, `docs/team-sync.md`, `docs/build-plan.md` (backlog line, if any) after the merge.
