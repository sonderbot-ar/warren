# Backlog #462: an opening balance is not the year end before it

Issue: https://github.com/sonderbot-ar/warren/issues/462 (from the #451 analyst) · Branch `backlog-462-opening-balance` · Version v0.10.73 when merged.

Status: Done (nov.30.2026), merged in `a610fe0` (PR #672).

## Problem

Exxon's three 2019 10-Qs (0000034088-19-000017, -000042, -000062) give `us-gaap:OperatingLeaseLiability` of 3.3B at **2019-01-01**, the balance on the day ASC 842 took effect. Exxon adopted it without restating earlier years (the transition ASU 2018-11 allows), so that figure is the 2019 opening balance after the transition adjustment; under ASC 840 operating leases were off the balance sheet. Ingest places an instant within `SAME_END_TOLERANCE_DAYS` (7) of a filing-calendar end under that end's label (`ingest.place_period_end`), so the three rows were stored as FY2018. Exxon gives no figure for that tag at 2018-12-31 (it had no operating lease liability on its balance sheet before ASC 842), so the annual read of FY2018 (and the quarterly read's Q4 2018) returned a lease liability Exxon's 2018 balance sheet never had. `facts._one_per_period` also takes the later date when two balances share a label, so had a 2018-12-31 figure existed, the adoption-day one would have won.

The same shape can come from any standard adopted on the first day of a year: ASC 606 (2018-01-01), ASC 326 (2020-01-01).

## Plan

**Step 0. This doc.**

**Step 1. Opening balances are stored without a label** (`domains/fundamentals/ingest.py`).

- New `is_opening_balance(calendar, end)`: true when `end` is the first of a month, is not itself a filing-calendar end, and the day before is a calendar end, both by exact date (not within `SAME_END_TOLERANCE_DAYS`). A 52/53-week filer's end can fall on the first of a month (J&J's FY2011 ended 2012-01-01; Apple's Q2 FY2017 on 2017-04-01); such a date is in the calendar, so it keeps its label. Limit: a 52/53-week filer that adopts a standard the day after an end that is not a month's last day (J&J on 2018-12-31, Apple on 2019-09-29) is not caught; no mapped tag has such a balance today (#671).
- Company facts carry only facts without dimensions, so rows tagged with the cumulative-effect members (`CumulativeEffectPeriodOfAdoptionAdjustmentMember`) never reach ingest; the rule sees only the adjusted total.
- `label_fact` returns `(None, None, None)` for such an instant: the row is still stored (the value is the filing's), but no labelled read takes it. Durations and cover-page facts are unchanged.
- `IngestResult.opening_balances` counts them per fact seen (within `unlabelled`), and `fundamentals ingest` prints it, e.g. "4 without a fiscal period (3 opening balances)": an operator's line, not a product output.
- `facts._one_per_period` (and every labelled read) drops a row whose `fiscal_year` is NULL (`domains/fundamentals/facts.py`, `_one_per_period`), so an unlabelled row is read by nothing that asks for a year or quarter.
- A re-ingest rewrites the label of rows already stored (`UPSERT_FACT` updates `fiscal_year` and `fiscal_period` on every run, whatever the document's fingerprint), so the snapshot is fixed by `fundamentals ingest --all` from the cached company facts, with no download.
- Tests (`tests/fundamentals/test_ingest.py`): the adoption day and a first of a quarter are opening balances and label to nothing; the period end and a date two days after keep their label; a duration ending on the first is unchanged; a 52/53-week next day that is not a first (Apple's 2025-09-28) keeps FY2025; J&J's 2012-01-01 year end, a first of the month that is in the calendar, keeps FY2011; an ingest stores the row unlabelled and counts it, and a re-ingest clears an old FY label.
- Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green; on the snapshot only the three Exxon rows change.

## Results (nov.30.2026, snapshot `warren-20261129T153808Z`)

- Survey before the change (SQL on `financial_facts` joined to `filing_labels.period_end` as the calendar): every stored non-cover instant dated the first of a month whose day before is a filing's own period end and which is not one itself. Exactly the three Exxon rows above; no other company, tag or date.
- `python -m domains.fundamentals ingest --all` from the cache: 0 new facts for every company; XOM "4 without a fiscal period (3 opening balances)", every other company 0 opening balances. A row-by-row compare of `financial_facts` (35,072 rows) before and after: only the three Exxon rows differ, label FY2018 to none, value unchanged; `filing_labels` identical.
- `get_facts` for Exxon's `operating_lease_liabilities` as of 2020-01-01: annual `[(2018, FY, 2019-01-01, 3.3B)]` before, nothing after; quarterly Q4 2018 likewise.
- No run reads `operating_lease_liabilities` (no code in `domains/` or `webapp/` names it), and `reported_period("XOM", "FY2018")` gives the same output before and after. `ingest.py` is not in the reading rules' import closure (`reading_rules.rules_modules()`), so the fingerprint and version (17) do not move; the label is data, rewritten by each re-ingest, as for #648.
- `python -m domains.analysis reproduce --all` after the re-ingest: 2764 of 2764 runs reproduce to the cent.

## Design review (nov.30.2026)

- **Analyst: GO, no blockers.** Checked all 26 first-of-month date groups stored: only Exxon's 2019-01-01 has the shape; every other (Apple 2017-04-01, J&J 2012-01-01 and 2023-01-01, Coca-Cola's quarter ends) is a calendar end and keeps its label; Walmart has no mapped February 1 instant; in the raw files every other day-after instant is on an unmapped tag (CAT's 606/842/326 adoption days, Microsoft's 2016-07-01), and would be left unplaced correctly if mapped. Taken: the wording that 52/53-week ends are never month ends was wrong (fixed in the doc and docstring); the test now uses J&J's real 2012-01-01 shape. Filed as #671: 52/53-week adoption days on any day (J&J 2018-12-31, Apple 2019-09-29; none on a mapped tag today), and a warning when one date gives many opening balances.
- **Professor: GO, no blockers.** Under ASU 2018-11's transition the adoption-day figure is the new year's opening balance, and leaving it unplaced rather than inventing an "opening" label is defensible and teachable. Taken: the transition method and the no-dimensions note are in the doc. ASC 842-10-65-1's own text was not reachable (FASB login; Deloitte and PwC hosts blocked).
- **Explainer: no blockers.** Taken: exact-date matching stated; the 52/53-week sentence fixed; the count's unit and the ingest line said to be operator output; which reads drop an unlabelled row named; the survey's query described; the re-ingest mechanism stated.
- **Product lead:** not asked; *Product impact* is none (no answer reads the item, no output changes).

## Alternatives considered

- **Label the adoption day as the next period's opening (FY2019 Q1 "open").** No read has an opening slot; a new label would have to be taught to every reader, for one row today.
- **Skip the fact at ingest.** Losing a filed value is worse than leaving it unplaced; an unplaced row is still in the database for an audit.
- **Fix it in the read (`_one_per_period` prefers the calendar's own end).** That keeps a FY2018 row that is not a FY2018 figure, and every direct SQL read (`not_quarterly_annual_sql` and friends) would need the same rule.
- **Any instant one day after a calendar end.** That would also catch a 52/53-week comparative a day off (Apple's ends are within tolerance by design); the first-of-month condition is the adoption-day shape and nothing else on today's data.

## Product impact

None for the brief's questions: no answer reads operating lease liabilities, and no output, code, param or text is added, renamed or removed. A future screen that shows Exxon's balance sheet for FY2018 would no longer show a lease liability Exxon did not report that year.

## Files to change

`domains/fundamentals/ingest.py`, `domains/fundamentals/__main__.py`, `tests/fundamentals/test_ingest.py`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.
