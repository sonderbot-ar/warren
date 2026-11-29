# Backlog #646: an annual figure in a quarterly filing, far from the 10-Ks' figure

Issue: https://github.com/sonderbot-ar/warren/issues/646 (from the analyst's review of PR #645) · Branch `backlog-646-annual-in-10q` · Version v0.10.65 when merged.

Status: Done (nov.29.2026). Merged as v0.10.65, merge commit `0b67342` (PR #650), after CI green and a gatekeeper GO. Steps 0 to 2 done, results below.

## Problem

Caterpillar's Q1 2011 10-Q (0001104659-11-027403, filed 2011-05-09) is the only 10-Q in the snapshot `warren-20261128T052153Z` with an annual (`FY`) duration fact on a mapped item: `us-gaap:AmortizationOfIntangibleAssets` = 15M dated 2010-01-01 to 2010-12-31. All three 10-Ks that give FY2010 say 76M; the 10-Q's own Q1 2011 figure is 22M and Caterpillar's quarterly amortization ran near 15M. So the fact is most likely the Q1 2010 comparative tagged with a full-year context: a wrong period length (SEC staff name the error: "context dates carried over from a prior period's filing"), not an annual figure. Nothing in Warren lists it today.

Does it reach a number? Checked on the snapshot: no. The annual read (`get_facts(..., frequency="annual")`) gives FY2010 amortization as 76M on every date from 2011-04-01 to 2013-06-01, in both modes. But only by a tie-break, not a rule: the FY2010 10-K dates its year 2009-12-31 to 2010-12-31 and the 10-Q 2010-01-01 to 2010-12-31, so they are two periods to `_rows_by_period`; `_one_per_period` keeps the first of two facts with the same end, and the 10-K's period sorts first by its start. In `latest` mode, from 2012-02-21 the FY2011 10-K gives 76M on the 10-Q's own dates too, and the newest version wins; in `first_reported` mode the first version of the 10-Q's period stays the 10-Q's 15M on every date, so only the tie-break keeps 76M there (`facts.py:170`, `sorted(periods)`, and the strict `>` at `facts.py:930`; analyst). Between 2011-05-09 and 2012-02-21 a 10-Q fact on the exact dates of the 10-K's year would have been the newest version and won. The quarterly read would carry it too: Q4 2010 is derived as the year less the nine months, 76 − 52 = 24M; with 15M it would be −37M, a negative amortization. Amortization is only an optional fallback (M2, beside depreciation), so no run used it; the exposure is the selection rule, which is a separate change (see Alternatives).

## Plan

**Step 0. This doc.**

**Step 1. The check, in the quality report.** New `domains/fundamentals/quarterly_annuals.py`:

- `annual_figures_in_quarterly_filings(conn, cik, as_of)`: every stored fact row on a mapped duration item (every tag, optional items too, as the misdated scan reads; raw rows, so the parts-as-whole rule does not apply, and the comparison is tag to tag anyway) with `fiscal_period = 'FY'`, in any unit, form `10-Q` or `10-Q/A`, filed on or before `as_of`; one entry per row. Its fiscal year is the row's stored `fiscal_year`, the filing calendar's placement the annual read keys on (not `filing_labels`, which places the filing, not the fact). For each, every figure 10-Ks and 10-K/As filed on or before `as_of` give the same item, tag, unit and fiscal year (any start date, since the two Caterpillar periods differ by a day; originals and amendments alike, oldest first).
- Every such figure is listed, with the 10-Q's figure as a share of each 10-K figure (10-Q ÷ 10-K): interim statements carry the quarter, the year to date and comparatives (Regulation S-X 10-01(c)), so a year-dated figure in a 10-Q is irregular on its own, and there is one in the whole snapshot (analyst).
- It is marked **far** when there is at least one 10-K figure, every one has the same sign as the 10-Q's (one of the other sign means not far), neither is zero, and the 10-Q's figure is outside half to twice *every* one of them (`FAR_RATIO = 2.0`; one 10-K figure inside the band clears it). A quarter tagged as a year is near a quarter of the year (Caterpillar: 15 against 76, 0.20); a 10-Q repeating last year's total, or one restated by a few percent, is near 1. The band is a judgment placed around the quarter's 0.25, not a published rule (professor); a half-year under a year's dates (about 0.5) can fall either side and nine months (about 0.75) inside, which is why every figure is listed. A sign difference is left to the sign-flip check (backlog #280). A figure with no 10-K figure to compare is listed ("no 10-K gives the year yet") and counted (`without_10k`), never far.
- Each entry carries ticker, item, tag, unit, fiscal year, period start and end, value, accession, form, filed date, `far`, and the 10-K figures (value, accession, filed date), sorted by item, year and filing.
- `QualityReport` gains `annual_in_quarterly` and a summary line "Annual figures in quarterly filings: N, far from the 10-Ks: M (informational; see below)", and a section "Annual figures in quarterly filings": what the check is, why (a quarter's figure under a full-year date), that nothing is changed, and one line per figure (**Far** first when far) with the 10-Q's EDGAR folder, the 10-K figures and the share. US-dollar figures in millions, others as is. Exit code unchanged (informational, as every audit section since #295).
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
  - a figure near the 10-K's is listed but not far;
  - another unit (shares) is read and compared only within its unit, and printed as is;
  - the quality report shows the line with **Far**, the shares, and a figure with no 10-K, its counts, and "None." with none.
- Reading rules: the new module is imported only by the quality report, which no run calls; the fingerprint test says whether a row is needed, and if it is, it goes under version 16 ("no run reads a different figure").
- Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green.

**Step 2. Real data.** On the restored snapshot: the check for all eight companies as of the latest ended day and on the first of every month from 2009-01 to 2026-12; expected Caterpillar FY2010 amortization, far, from 2011-05-09 on, and nothing else (any other figure is named here with its filing). Count every 10-Q `FY` duration fact in the snapshot (expected: one, analyst) and the `without_10k` count (expected 0). Show the annual read's FY2010 figure on 2011-06-01 is still 76M (unchanged; nothing here changes a read). `reproduce --all` to the cent.

## Results (Step 2, nov.29.2026)

On the restored snapshot `warren-20261128T052153Z`:

- 10-Q and 10-Q/A facts with `fiscal_period = 'FY'` on mapped duration items, any unit: 1, Caterpillar's amortization of 15M (0001104659-11-027403).
- As of 2026-11-28: Caterpillar 1 figure, 1 far, `without_10k` 0; the other seven companies none. The quality report (`python -m domains.fundamentals report --ticker CAT`) lists it with the three 10-K figures of 76M, each "the 10-Q's is 0.20 of it"; exit 0.
- On the first of every month from 2009-01 to 2026-12, every company: only that figure, far from 2011-06-01 on (one 10-K to compare until 2012-02-01, two to 2013-02-01, three since), nothing else.
- The annual read's FY2010 amortization on 2011-06-01 is still 76M (0001104659-11-008938): nothing here changes a read.
- `reproduce --all`: 1850 of 1850 runs reproduce to the cent. No data was added, so no new snapshot.

## Design review (nov.29.2026)

- **Explainer.** Thirteen guesses, the rule's details first; taken in Step 1: one 10-K figure of the other sign means not far; far needs every 10-K figure outside the band; originals and amendments are all compared; the fiscal year is the fact's stored one, not the filing's label; raw rows; zeros never far; the ratio is 10-Q ÷ 10-K; one entry per fact row; `without_10k` is printed. Not taken: defining the brief's questions and the reading-rules fingerprint here (both are the repo's standing terms, linked from `docs/team-sync.md`); Caterpillar's quarterly figures are the analyst's reading of its 10-Qs, kept as "most likely".
- **Analyst, GO.** One 10-Q `FY` duration fact in the snapshot, in any unit; nothing else found or missed. Taken: the Problem now says `first_reported` keeps 76M only by the tie-break, on every date, with lines, and names the quarterly exposure (Q4 2010 would read −37M); every 10-Q annual figure is listed with its share, far ones marked, since half-year or nine-month mis-tags sit near or inside the band; any unit, not only US dollars; Step 2 expects `without_10k` 0. The quarterly exposure goes into the selection-rule backlog item.
- **Professor, GO.** The SEC staff notice of 2022-01-14 is quoted rightly. Taken: prior art in the module docstring and below (DQC_0006, DQC_0108 both miss this shape); the band called a judgment; the share printed on each line. Ideas filed: a DQC_0108-style check inside one filing.
- **Front-end lead.** "None" holds (the app never reads the quality report). Taken: the questions named are Q2, and Q3 and Q7–Q9 through D&A, not Q1 and Q4–Q5; a later selection-rule change that skips such a figure needs a coded note.

## Alternatives considered

- **Prior art.** XBRL US DQC_0006 checks a period's length against the filing's period focus (a year for FY): both Caterpillar dates are a year, so it passes. DQC_0108 flags a shorter period larger than a longer one for the same concept inside one filing: 15 is smaller, so it passes. Neither compares across filings, which is what this adds.

- **Leave 10-Q annual facts out of the annual read.** The real fix for the exposure in the Problem: a 10-Q is not where a year's figure is filed. But it changes the selection rule (a reading-rules version, every fingerprint), for a case that changes no number today, so it is filed as its own backlog item for a design of its own rather than folded into a report check.
- **Compare with the 10-Q's own quarters** (a 15M "year" beside Q1 2010's 15M). Closer to the cause, but a 10-Q carries only one or two quarters, and the 10-K's figure is what the read would have taken; the ratio to it is what says the period is wrong.
- **A ratio of the period's length** (days between start and end). Both Caterpillar dates are a full year, so length cannot see it; the value is the only tell.
- **Fold it into the misdated-figure scan.** That scan looks for an equal figure under the wrong year; this is a wrong figure under the right year. Different shape, different test, one section each.

## Product impact

None. The check reads facts and prints in the fundamentals quality report; no run, note, output, code or text the app reads is added, renamed or removed. Brief questions served indirectly: Q2 (five fiscal years from the annual read), and Q3 and Q7–Q9 through D&A, where amortization is a fallback, since a figure under the wrong period is now listed for a person to read. If the separate selection-rule change ever skips such a figure, it needs a coded note (title, sentence, lesson, as `misdated_fact_left_out`) and its own Product impact. Nothing for the front-end team to change.

## Files to change

`domains/fundamentals/quarterly_annuals.py` (new), `domains/fundamentals/quality.py`, `tests/fundamentals/test_quarterly_annuals.py` (new), this doc; `domains/analysis/reading_rules.md` only if the fingerprint test asks; on merge `docs/versions.md`, `docs/team-sync.md`. `docs/structure-guide.md` and `docs/build-plan.md` unchanged (backlog item, no decision changes).
