# Backlog #623 item 4: the misdated-figure scan takes a filing's year from its own period

Issue: https://github.com/sonderbot-ar/warren/issues/623 (item 4, from the gatekeeper's review of PR #622) · Branch `backlog-623-own-period` · Version v0.10.64 when merged.

Status: In progress (nov.29.2026). Steps 0 and 1 built; Step 2 (real data, no code of its own) done, results below.

## Problem

The misdated-figure scan (`domains/fundamentals/misdating.py`, v0.10.57 and v0.10.63) refuses a candidate when "a filing on another year gives Y the same figure": a second, independent source. To tell "another year's report" from "a copy of the same report" (a 10-K/A that re-files the 10-K), it gives each filing a year, `report_year`: the newest fiscal year the filing gives any annual figure for.

That is a guess from what a filing *contains* rather than what it *is*. The gatekeeper's worry was a 10-K that tags a figure for a *later* year, which would push its year forward. Building the tests showed that cannot reach the scan: the database refuses any fact whose period ends after its filing date (migration 0003's trigger), so a fact's fiscal year is never past its filing's own year. The guess can still go wrong the other way, falling *short* of the own year, when every annual figure a filing gives on the lines the scan reads is a comparative:

- A 10-Q that repeats last year's total (say Q1 2017's 10-Q gives FY2016's −320) gets year 2016, the same as the FY2016 10-K, so the scan calls it a copy of that 10-K and ignores it as a second source. Both filings' 2016 figures are then proposed as candidates, when the later report confirms the figure.
- A 10-K whose own-year lines all sit outside the scan's items, with only comparatives inside, would be "the year before's report" in the same way. No real 10-K does this today (Step 2), but nothing stops it.

The gatekeeper found nothing of this kind in today's data (the 216 month-starts give exactly the two listed rows) and suggested "the filing's own period of report". Warren already stores it: since v0.9.52 (backlog #310) `filing_labels` holds each 10-K's and 10-Q's own period end (the latest end among its durations of the form's length that end *by its filing date*, so a later year's figure can never be its own period) and the fiscal year Warren's filing calendar places it in, the same calendar that gives every fact its `fiscal_year`. It stands in for the filing's required context, the period reported as `dei:DocumentPeriodEndDate` (EDGAR Filer Manual 6.5.19–6.5.20; XBRL US rule DQC_0036 checks the two agree). No new download is needed: the SEC submissions index's `reportDate` says the same thing, but Warren does not keep it per filing, and adding it means a new ingest step and migration for a check that has never fired.

## Plan

**Step 0. This doc.**

**Step 1. A filing's year from its own period.** In `misdating_candidates`:

- Read the company's `filing_labels` (`accession_no`, `fiscal_year`) for filings on or before `as_of`, once per call.
- A filing's year is its label's `fiscal_year` when the label has one. Only when it has none (no row, as in a database whose filings were ingested before backlog #310 and not since, or a period the calendar cannot place) does the scan fall back to today's guess, the newest fiscal year of its annual figures. The rest of the rule is unchanged: amendments of the same report still do not corroborate, because a 10-K/A's own period is its 10-K's.
- A 10-Q is placed in its own fiscal year too (today it gets the year of the annual figure it gives). A 10-Q of the *same* fiscal year as a 10-K (a Q2 10-Q repeating the prior year's total, filed before the next 10-K) is on another year than a 10-K giving that prior year, so it corroborates; a 10-Q can never have the same year as the 10-K whose own year it repeats, because no fact ends after its filing.
- Point in time: a label is read only for a filing whose `filed_at` (the label's own, equal to its facts') is on or before `as_of`. Labels are rebuilt on every ingest from the whole filing calendar, which can renumber years (backlog #310); the facts' `fiscal_year` comes from the same rebuild, so the label adds no exposure the facts did not already have.
- A label whose own period came from `_primary_periods`' majority-end fallback (a filing with no duration of its form's length) is used as it stands; Step 2 counts how many 10-K/As have one and whether any gets a year other than its 10-K's.
- Module docstring: the year rule now reads "a filing's year is the fiscal year of its own period (`filing_labels`, …), so a filing whose annual figures are all comparatives (a 10-Q repeating last year's total) is still the later year's report; only a filing with no placed label falls back …", keeping the P&G and Exxon amendment examples. The quality report's section text names no year rule and needs no change.
- Tests (`tests/fundamentals/test_misdating.py`, labels written by hand beside the hand-written facts):
  - the 10-Q case above, labelled: not found (today's code finds two; the test fails on it);
  - the 10-K whose scanned figures are all comparatives, labelled: not found (fails on today's code too);
  - a 10-K/A labelled with its 10-K's year is still a copy;
  - a label and the old guess agree: the existing Coca-Cola shape gives the same candidate with labels written;
  - fallback: a filing with no label row, and one whose label has no fiscal year, take the newest annual year (every existing test runs without labels, so they cover it too);
  - point in time: a label of a filing filed after `as_of` is never read.
- Reading rules: the scan feeds no run, but `misdating.py` is in the fingerprinted modules, so a row is added under version 16 ("no run reads a different figure").
- Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green.

**Step 2. Real data.** On the restored snapshot: for every company and every filing with annual facts, compare the label's year with the old guess and write the count here (expected: equal for every 10-K and 10-K/A with a label; any difference named with its filing). Count the 10-Qs that give an `FY` figure, and the 10-K/As whose label came from the majority-end fallback. A difference that changes a candidate is written here and read before merging; a difference that changes none is only written here. `misdated-scan` as of the latest day lists exactly Coca-Cola FY2016 and FY2019, "listed", exit 0; `misdating_candidates` on the first of every month from 2009-01 to 2026-12 finds those two and nothing else, or a difference is written here with its filings. `reproduce --all` to the cent (the scan only reads).

## Results (Step 2, nov.29.2026)

On the restored snapshot `warren-20261128T052153Z`:

- Label year against the old guess, for every filing with annual US-dollar flow facts: 137 of 137 10-Ks and 3 of 3 10-K/As equal (Apple 0001193125-10-012091, P&G 0000080424-20-000059 and Exxon 0001193125-11-050134 each share their 10-K's own period end, so none came from the majority-end fallback in a way that moves its year). One 10-Q differs: Caterpillar's Q1 2011 10-Q (0001104659-11-027403), label 2011, guess 2010. Its only annual fact is amortization of intangibles of 15M dated over all of 2010, against 76M in all three 10-Ks that give FY2010; it is most likely the Q1 2010 comparative under a full-year date (a wrong period, not a real annual figure). It equals no other figure, so it changes no candidate. Filed as a backlog issue for the period-length checks.
- No label of a filing the scan reads lacks a fiscal year; the one label with none (Coca-Cola's 10-Q/A 0000021344-24-000019) has no annual facts.
- `misdated-scan` (as of 2026-11-27) lists Coca-Cola FY2016 (−320M, 0000021344-17-000009) and FY2019 (+27M, 0000021344-21-000008), both "listed", "none" for the other seven; exit 0.
- `misdating_candidates` on the first of every month from 2009-01 to 2026-12, every company, with the new code and with the old: the same two rows (FY2016 from 2017-03-01, 118 months; FY2019 from 2021-03-01, 70 months), nothing else.
- `reproduce --all`: 1850 of 1850 runs reproduce to the cent. No data was added, so no new snapshot.

## Design review (nov.29.2026)

- **Explainer.** Two blockers, both taken. (1) The doc never said what happens to a 10-Q of the same fiscal year as a 10-K: now said in Step 1 (it is on another year than the 10-K whose year it repeats, since no fact ends after its filing). (2) Labels are rebuilt on every ingest from the whole calendar: now said in Step 1's point-in-time bullet (the facts' `fiscal_year` comes from the same rebuild, so no new exposure). Notes taken: the worked example now names its figures; the majority-end fallback is counted in Step 2; the docstring's new text is quoted; what a Step 2 difference means for the merge is said. Not taken: "#623" naming two items is the issue's own numbering, and each doc says which item.
- **Professor, GO.** The label stands in for the EDGAR required context (`dei:DocumentPeriodEndDate`, EFM 6.5.19–6.5.20, DQC_0036): taken, named in the Problem. A 10-K/A whose period came from the majority-end fallback: counted in Step 2 (none differs from its 10-K). The P&G and Exxon amendment examples stay in the docstring. Not taken: reading `reportDate` for a sample of filings (a new download for a check that agrees with every 10-K's own facts; left as the Alternatives say).
- **Analyst, GO.** Dating a filing by its own period of report is what a practitioner does; on the eight companies it changes no candidate (its own sweep with the label query stubbed out agrees). Taken: the Caterpillar finding in the results, and a docstring line saying a filing with no placed label keeps the old guess on purpose. The Caterpillar figure's wrong period is a separate issue, not this PR.
- **Building the tests** showed the gatekeeper's original case cannot occur: the test fixture's insert of a 2017 figure into a 10-K filed in February 2017 was refused by migration 0003's trigger. The Problem section was rewritten around the direction the guess can really go wrong.

## Alternatives considered

- **The submissions index's `reportDate`.** The SEC's own period of report per accession. Equal in meaning to the label's period end; it needs a new column or table, a migration and a change to ingest, and an older database would need a re-ingest. The label is already stored and rebuilt on every ingest. If a label and `reportDate` ever disagree, that is a backlog #310 question for the labels, not for this scan.
- **The SEC's `fy` tag on the filing (`filed_fiscal_year`).** It is the filer's own word, and backlog #310 found filings where it disagrees with the calendar (Apple's and Caterpillar's renumbered years). The facts' `fiscal_year` comes from the calendar, so the filing's year must too, or a filing could be "another year" by label and "the same year" by its facts.
- **Leave it.** It has never fired. But the guess is the one place the scan reads a year from what a filing *contains* rather than what it *is*, and the fix costs one query.

## Product impact

None. The scan reads facts and prints; no run, note, output or field changes. It serves the trust behind the cost-of-debt chart's `misdated_fact_left_out` note (brief Q5; the `cost_of_debt` cell on Q3, Q4 and Q8): a candidate is less likely to be a false alarm. Nothing for the front-end team to change.

## Files to change

`domains/fundamentals/misdating.py`, `tests/fundamentals/test_misdating.py`, `domains/analysis/reading_rules.md` (a row under version 16), this doc; on merge `docs/versions.md`, `docs/team-sync.md`. `docs/structure-guide.md` and `docs/build-plan.md` unchanged (no decision changes; backlog item).
