# Backlog #646: an annual figure in a quarterly filing, far from the 10-Ks' figure

Issue: https://github.com/sonderbot-ar/warren/issues/646 (from the analyst's review of PR #645) · Branch `backlog-646-annual-in-10q` · Version v0.10.65 when merged.

Status: In progress (nov.29.2026).

## Problem

Caterpillar's Q1 2011 10-Q (0001104659-11-027403, filed 2011-05-09) is the only 10-Q in the snapshot `warren-20261128T052153Z` with an annual (`FY`) duration fact on a mapped item: `us-gaap:AmortizationOfIntangibleAssets` = 15M dated 2010-01-01 to 2010-12-31. All three 10-Ks that give FY2010 say 76M; the 10-Q's own Q1 2011 figure is 22M and Caterpillar's quarterly amortization ran near 15M. So the fact is most likely the Q1 2010 comparative tagged with a full-year context: a wrong period length (SEC staff name the error: "context dates carried over from a prior period's filing"), not an annual figure. Nothing in Warren lists it today.

Does it reach a number? Checked on the snapshot: no. The annual read (`get_facts(..., frequency="annual")`) gives FY2010 amortization as 76M on every date from 2011-04-01 to 2013-06-01, in both modes. But only by a tie-break, not a rule: the FY2010 10-K dates its year 2009-12-31 to 2010-12-31 and the 10-Q 2010-01-01 to 2010-12-31, so they are two periods to `_rows_by_period`; `_one_per_period` keeps the first of two facts with the same end, and the 10-K's period sorts first by its start. From 2012-02-21 the FY2011 10-K gives 76M on the 10-Q's own dates too, and the newest version wins. Between 2011-05-09 and 2012-02-21 a 10-Q fact on the exact dates of the 10-K's year would have been the newest version and won. Amortization is only an optional fallback (M2, beside depreciation), so no run used it; the exposure is the selection rule, which is a separate change (see Alternatives).

## Plan

**Step 0. This doc.**

**Step 1. The check, in the quality report.** New `domains/fundamentals/quarterly_annuals.py`:

- `annual_figures_in_quarterly_filings(conn, cik, as_of)`: every fact on a mapped duration item (every tag, optional items too, as the misdated scan reads) with `fiscal_period = 'FY'`, unit `USD`, form `10-Q` or `10-Q/A`, filed on or before `as_of`. For each, the figures 10-Ks and 10-K/As filed on or before `as_of` give the same item, tag and fiscal year (any start date, since the two Caterpillar periods differ by a day).
- A finding when there is at least one 10-K figure, every one has the same sign as the 10-Q's, and the 10-Q's figure is outside half to twice every one of them (`FAR_RATIO = 2.0`). A quarter tagged as a year is near a quarter of the year (Caterpillar: 15 against 76, 0.20); a 10-Q repeating last year's total, or one restated by a few percent, is near 1. Half sits between. A sign difference is left to the sign-flip check (backlog #280). A 10-Q figure with no 10-K figure to compare is counted (`without_10k`) but not listed: nothing says what the year should be.
- Each finding carries ticker, item, tag, fiscal year, period start and end, value, accession, form, filed date, and the 10-K figures it was compared with (value, accession, filed date), sorted by item, year and filing.
- `QualityReport` gains `annual_in_quarterly` and a summary line "Annual figures in quarterly filings far from the 10-Ks: N (informational; see below)", and a section of that name: what the check is, why (a quarter's figure under a full-year date), that nothing is changed, and one line per finding with the 10-Q's EDGAR folder and the 10-K figures. Exit code unchanged (informational, as every audit section since #295).
- Point in time: only facts and 10-Ks filed on or before `as_of`; a finding can appear only once its 10-Q is filed, and can go away only if a later 10-K's figure for the year moves near it.
- Tests in `tests/fundamentals/test_quarterly_annuals.py`, on the Test Corp fixture with facts added by hand in Caterpillar's shape:
  - the fixture alone: no finding, `without_10k` 0;
  - Caterpillar's shape (10-K 76 dated from the day before the year, 10-Q 15 on the year's own dates): found, with its 10-K figure;
  - a 10-Q repeating the 10-K's figure, and one 10% off: not found;
  - a 10-Q figure more than twice the 10-K's: found;
  - a 10-Q figure of the other sign: not found;
  - no 10-K yet for the year: not found, counted in `without_10k`; found once the 10-K is filed by `as_of`;
  - a 10-K filed after `as_of` is not compared; a 10-Q filed after `as_of` is not read;
  - a 10-K figure on another tag of the same item is not compared;
  - a non-USD unit (shares) is not read;
  - the quality report shows the section and its count, and "None." with none.
- Reading rules: the new module is imported only by the quality report, which no run calls; the fingerprint test says whether a row is needed, and if it is, it goes under version 16 ("no run reads a different figure").
- Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green.

**Step 2. Real data.** On the restored snapshot: the check for all eight companies as of the latest ended day and on the first of every month from 2009-01 to 2026-12; expected Caterpillar FY2010 amortization from 2011-05-09 on, and nothing else (any other finding is named here with its filing). Count every 10-Q `FY` duration fact in the snapshot (expected: one) and the `without_10k` count. Show the annual read's FY2010 figure on 2011-06-01 is still 76M (unchanged; nothing here changes a read). `reproduce --all` to the cent.

## Alternatives considered

- **Leave 10-Q annual facts out of the annual read.** The real fix for the exposure in the Problem: a 10-Q is not where a year's figure is filed. But it changes the selection rule (a reading-rules version, every fingerprint), for a case that changes no number today, so it is filed as its own backlog item for a design of its own rather than folded into a report check.
- **Compare with the 10-Q's own quarters** (a 15M "year" beside Q1 2010's 15M). Closer to the cause, but a 10-Q carries only one or two quarters, and the 10-K's figure is what the read would have taken; the ratio to it is what says the period is wrong.
- **A ratio of the period's length** (days between start and end). Both Caterpillar dates are a full year, so length cannot see it; the value is the only tell.
- **Fold it into the misdated-figure scan.** That scan looks for an equal figure under the wrong year; this is a wrong figure under the right year. Different shape, different test, one section each.

## Product impact

None. The check reads facts and prints in the fundamentals quality report; no run, note, output, code or text the app reads is added, renamed or removed. Brief questions served indirectly: Q1 (a reported figure) and the trust behind every number on Q3–Q5, since a figure under the wrong period is now listed for a person to read. Nothing for the front-end team to change.

## Files to change

`domains/fundamentals/quarterly_annuals.py` (new), `domains/fundamentals/quality.py`, `tests/fundamentals/test_quarterly_annuals.py` (new), this doc; `domains/analysis/reading_rules.md` only if the fingerprint test asks; on merge `docs/versions.md`, `docs/team-sync.md`. `docs/structure-guide.md` and `docs/build-plan.md` unchanged (backlog item, no decision changes).
