# Backlog #462: an opening balance is not the year end before it

Issue: https://github.com/sonderbot-ar/warren/issues/462 (from the #451 analyst) · Branch `backlog-462-opening-balance` · Version v0.10.73 when merged.

Status: In progress (nov.30.2026).

## Problem

Exxon's three 2019 10-Qs (0000034088-19-000017, -000042, -000062) give `us-gaap:OperatingLeaseLiability` of 3.3B at **2019-01-01**, the balance on the day ASC 842 took effect. Ingest places an instant within `SAME_END_TOLERANCE_DAYS` (7) of a filing-calendar end under that end's label (`ingest.place_period_end`), so the three rows were stored as FY2018. Exxon gives no figure for that tag at 2018-12-31 (it had no operating lease liability on its balance sheet before ASC 842), so the annual read of FY2018 (and the quarterly read's Q4 2018) returned a lease liability Exxon's 2018 balance sheet never had. `facts._one_per_period` also takes the later date when two balances share a label, so had a 2018-12-31 figure existed, the adoption-day one would have won.

The same shape can come from any standard adopted on the first day of a year: ASC 606 (2018-01-01), ASC 326 (2020-01-01).

## Plan

**Step 0. This doc.**

**Step 1. Opening balances are stored without a label** (`domains/fundamentals/ingest.py`).

- New `is_opening_balance(calendar, end)`: true when `end` is the first of a month, is not itself a filing-calendar end, and the day before is a calendar end. A 52/53-week filer's ends fall on a weekday, never the last day of a month by rule, so the day after is never the first of a month unless the year ended on a month's last day, in which case it is that calendar case.
- `label_fact` returns `(None, None, None)` for such an instant: the row is still stored (the value is the filing's), but no labelled read takes it. Durations and cover-page facts are unchanged.
- `IngestResult.opening_balances` counts them (within `unlabelled`); `fundamentals ingest` prints the count.
- A re-ingest rewrites the label of rows already stored (`UPSERT_FACT` updates `fiscal_year` and `fiscal_period`), so the snapshot is fixed by `fundamentals ingest --all` from the cached company facts, with no download.
- Tests (`tests/fundamentals/test_ingest.py`): the adoption day and a first of a quarter are opening balances and label to nothing; the period end and a date two days after keep their label; a duration ending on the first is unchanged; a 52/53-week next day (Apple's 2025-09-28) keeps FY2025; a first of the month that is itself a calendar end keeps its label; an ingest stores the row unlabelled and counts it, and a re-ingest clears an old FY label.
- Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green; on the snapshot only the three Exxon rows change.

## Results (nov.30.2026, snapshot `warren-20261129T153808Z`)

- Survey before the change: every stored non-cover instant dated the first of a month whose day before is a filing's own period end and which is not one itself. Exactly the three Exxon rows above; no other company, tag or date.
- `python -m domains.fundamentals ingest --all` from the cache: 0 new facts for every company; XOM "4 without a fiscal period (3 opening balances)", every other company 0 opening balances. A row-by-row compare of `financial_facts` (35,072 rows) before and after: only the three Exxon rows differ, label FY2018 to none, value unchanged; `filing_labels` identical.
- `get_facts` for Exxon's `operating_lease_liabilities` as of 2020-01-01: annual `[(2018, FY, 2019-01-01, 3.3B)]` before, nothing after; quarterly Q4 2018 likewise.
- No run reads `operating_lease_liabilities` (no code in `domains/` or `webapp/` names it), and `reported_period("XOM", "FY2018")` gives the same output before and after. `ingest.py` is not in the reading rules' import closure (`reading_rules.rules_modules()`), so the fingerprint and version (17) do not move; the label is data, rewritten by each re-ingest, as for #648.
- `python -m domains.analysis reproduce --all` after the re-ingest: 2764 of 2764 runs reproduce to the cent.

## Alternatives considered

- **Label the adoption day as the next period's opening (FY2019 Q1 "open").** No read has an opening slot; a new label would have to be taught to every reader, for one row today.
- **Skip the fact at ingest.** Losing a filed value is worse than leaving it unplaced; an unplaced row is still in the database for an audit.
- **Fix it in the read (`_one_per_period` prefers the calendar's own end).** That keeps a FY2018 row that is not a FY2018 figure, and every direct SQL read (`not_quarterly_annual_sql` and friends) would need the same rule.
- **Any instant one day after a calendar end.** That would also catch a 52/53-week comparative a day off (Apple's ends are within tolerance by design); the first-of-month condition is the adoption-day shape and nothing else on today's data.

## Product impact

None for the brief's questions: no answer reads operating lease liabilities, and no output, code, param or text is added, renamed or removed. A future screen that shows Exxon's balance sheet for FY2018 would no longer show a lease liability Exxon did not report that year.

## Files to change

`domains/fundamentals/ingest.py`, `domains/fundamentals/__main__.py`, `tests/fundamentals/test_ingest.py`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.
