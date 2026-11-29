# Backlog #623 item 4: the misdated-figure scan takes a filing's year from its own period

Issue: https://github.com/sonderbot-ar/warren/issues/623 (item 4, from the gatekeeper's review of PR #622) · Branch `backlog-623-own-period` · Version v0.10.64 when merged.

Status: In progress (nov.29.2026).

## Problem

The misdated-figure scan (`domains/fundamentals/misdating.py`, v0.10.57 and v0.10.63) refuses a candidate when "a filing on another year gives Y the same figure": a second, independent source. To tell "another year's report" from "a copy of the same report" (a 10-K/A that re-files the 10-K), it gives each filing a year, `report_year`: the newest fiscal year the filing gives any annual figure for.

That is a guess from the facts, and it breaks in one direction. A 10-K that tags a figure for a *later* fiscal year under `FY` (a subsequent event, a commitment or guidance tagged as next year's flow) gets that later year. Then:

- The FY2016 10-K tags one 2017 figure, so its `report_year` is 2017.
- The FY2017 10-K repeats 2016's figure, a true corroboration of the FY2016 10-K's figure.
- The scan sees two filings with `report_year` 2017, calls the FY2017 10-K a copy of the same report, ignores the corroboration and proposes a candidate that is wrong.

The reverse also happens: an amendment of the FY2016 10-K that adds such a figure gets 2017 and stops being "the same report", so it corroborates its own original.

The gatekeeper found nothing of this kind in today's data (the 216 month-starts give exactly the two listed rows) and suggested "the filing's own period of report". Warren already stores it: since v0.9.52 (backlog #310) `filing_labels` holds each 10-K's and 10-Q's own period end (the latest end among its durations of the form's length that end *by its filing date*, so a later year's figure can never be its own period) and the fiscal year Warren's filing calendar places it in, the same calendar that gives every fact its `fiscal_year`. No new download is needed: the SEC submissions index's `reportDate` says the same thing, but Warren does not keep it per filing, and adding it means a new ingest step and migration for a check that has never fired.

## Plan

**Step 0. This doc.**

**Step 1. A filing's year from its own period.** In `misdating_candidates`:

- Read the company's `filing_labels` (`accession_no`, `fiscal_year`) for filings on or before `as_of`, once per call.
- A filing's year is its label's `fiscal_year` when the label has one. Only when it has none (no row, as in a database whose filings were ingested before backlog #310 and not since, or a period the calendar cannot place) does the scan fall back to today's guess, the newest fiscal year of its annual figures. The rest of the rule is unchanged: amendments of the same report still do not corroborate, because a 10-K/A's own period is its 10-K's.
- A 10-Q that gives a fiscal year a figure is placed in its own fiscal year too (today it gets the year of the annual figure it gives). It is another report, so it already corroborates whenever its year differs from the 10-K's; Step 2 counts whether any real 10-Q gives an `FY` figure at all.
- Point in time: a label is read only for a filing filed by `as_of`, and its year comes from the same calendar as the facts' `fiscal_year`, so the scan uses no date or year a fact does not already carry.
- Module docstring: "A filing's year is the fiscal year of its own period (`filing_labels`), …"; the quality report's section text names no year rule and needs no change.
- Tests (`tests/fundamentals/test_misdating.py`, labels written by hand beside the hand-written facts):
  - the case above: an FY2016 10-K labelled 2016 that also tags a 2017 figure, and an FY2017 10-K labelled 2017 that repeats 2016's figure: not found (today's code finds it; the test fails on it);
  - its mirror: an FY2016 10-K/A labelled 2016 that adds a 2017 figure still does not corroborate the FY2016 10-K;
  - a label and the old guess agree: the existing Coca-Cola shape gives the same candidate with labels written;
  - fallback: a filing with no label row, and one whose label has no fiscal year, take the newest annual year (every existing test runs without labels, so they cover it too);
  - point in time: a label of a filing filed after `as_of` is never read.
- Reading rules: the scan feeds no run, but `misdating.py` is in the fingerprinted modules, so a row is added under version 16 ("no run reads a different figure").
- Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green.

**Step 2. Real data.** On the restored snapshot: for every company and every filing with annual facts, compare the label's year with the old guess and write the count here (expected: equal for every 10-K and 10-K/A with a label; any difference named with its filing). Count the 10-Qs that give an `FY` figure. `misdated-scan` as of the latest day lists exactly Coca-Cola FY2016 and FY2019, "listed", exit 0; `misdating_candidates` on the first of every month from 2009-01 to 2026-12 finds those two and nothing else, or a difference is written here with its filings. `reproduce --all` to the cent (the scan only reads).

## Alternatives considered

- **The submissions index's `reportDate`.** The SEC's own period of report per accession. Equal in meaning to the label's period end; it needs a new column or table, a migration and a change to ingest, and an older database would need a re-ingest. The label is already stored and rebuilt on every ingest. If a label and `reportDate` ever disagree, that is a backlog #310 question for the labels, not for this scan.
- **The SEC's `fy` tag on the filing (`filed_fiscal_year`).** It is the filer's own word, and backlog #310 found filings where it disagrees with the calendar (Apple's and Caterpillar's renumbered years). The facts' `fiscal_year` comes from the calendar, so the filing's year must too, or a filing could be "another year" by label and "the same year" by its facts.
- **Leave it.** It has never fired. But the guess is the one place the scan reads a year from what a filing *contains* rather than what it *is*, and the fix costs one query.

## Product impact

None. The scan reads facts and prints; no run, note, output or field changes. It serves the trust behind the cost-of-debt chart's `misdated_fact_left_out` note (brief Q5; the `cost_of_debt` cell on Q3, Q4 and Q8): a candidate is less likely to be a false alarm. Nothing for the front-end team to change.

## Files to change

`domains/fundamentals/misdating.py`, `tests/fundamentals/test_misdating.py`, `domains/analysis/reading_rules.md` (a row under version 16), this doc; on merge `docs/versions.md`, `docs/team-sync.md`. `docs/structure-guide.md` and `docs/build-plan.md` unchanged (no decision changes; backlog item).
