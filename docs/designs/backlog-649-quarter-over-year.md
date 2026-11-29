# Backlog #649: a shorter period larger than the longer period it sits in, inside one filing

Issue: https://github.com/sonderbot-ar/warren/issues/649 (from the professor's review of `docs/designs/backlog-646-annual-in-10q.md`) · Branch `backlog-649-quarter-over-year` · Version v0.10.66 when merged.

Status: In progress (nov.29.2026).

## Problem

A flow that cannot be negative in any part of a period (revenue, cost of revenue, depreciation, capex, interest paid) adds up over time: a quarter's figure can never be larger than the year-to-date or the year that contains it. When a filing gives the shorter figure larger, one of the two carries the wrong period or the wrong value: a full-year context on a quarter's figure (the Caterpillar shape of #646, seen from the other side), a year-to-date figure tagged with the quarter's dates, or a typo in the scale. XBRL US names the check DQC_0108 ("Fact Value Consistency Over Time"): inside one filing, for the same concept and dimensions, a fact whose period lies inside a longer one must not be larger, on elements whose balance cannot be negative.

Warren's fundamentals quality report checks quarters against their year across filings (the derivation and the "quarters don't add up" line) and, since #646, a 10-Q's year against the 10-Ks'. It never checks the periods one filing gives against each other. A filing is the one place where both figures come from the same preparer on the same day, so a clash there points at the tagging, not at a restatement.

## Plan

**Step 0. This doc.**

**Step 1. The check, in the quality report.** New `domains/fundamentals/nested_periods.py`:

- `NON_NEGATIVE_ITEMS`: the mapped duration items whose figure cannot be negative in any sub-period, so the sum over time only grows: `revenue`, `cost_of_revenue`, `operating_expenses`, `depreciation_amortization`, `depreciation`, `amortization_intangibles`, `capex`, `interest_expense`, `interest_paid`, `interest_paid_on_debt`, `interest_capitalized`, `finance_lease_interest`. Left out: anything that can be a loss or a benefit (operating income, pretax income, tax, net income, discontinued operations, `debt_extinguishment_in_interest`, `interest_not_on_debt`), and `diluted_shares`, a weighted average, where a quarter's average can rightly exceed the year's.
- `nested_period_clashes(conn, cik, as_of)`: for every filing (accession) filed on or before `as_of`, every pair of stored fact rows on one of those items with the same tag and unit where the shorter period lies inside the longer (longer start ≤ shorter start, shorter end ≤ longer end, and the two differ), both values zero or above, and the shorter's value is larger than the longer's. Raw rows, every tag, optional items too, every form (10-K, 10-Q and amendments). One entry per pair; each carries ticker, item, tag, unit, accession, form, filed date, both periods with their stored `fiscal_year` and `fiscal_period`, both values, and the shorter's share of the longer. Sorted by item, filing date, accession and periods.
- A negative figure on one side is the sign-flip check's (#280) and is not compared.
- `QualityReport` gains `nested_clashes`, a summary line "Shorter periods larger than the longer period they sit in, inside one filing: N (informational; see below)" and a section of that name: what the check is (DQC_0108-style), why (a figure under the wrong period, or the wrong value), which items, that nothing is changed, and one line per pair with the EDGAR folder. US-dollar figures in millions, others as is. Exit code unchanged (informational).
- Point in time: only filings on or before `as_of`; a clash appears when its filing is filed and never goes away (a filing does not change).
- Tests in `tests/fundamentals/test_nested_periods.py`, on the Test Corp fixture with facts added by hand:
  - the fixture alone: no clash;
  - a 10-Q whose Q3 revenue is larger than its nine-month figure: found, with both periods and the share;
  - a 10-K whose year is smaller than a quarter it gives: found;
  - equal figures: not found; the shorter smaller: not found;
  - the two periods in different filings: not compared;
  - another tag of the same item in the same filing: not compared; another unit: not compared;
  - a period that overlaps but does not lie inside (Q2 against Q1–Q2 is inside; Q3 against the six months is not): not compared;
  - an item that can be negative (operating income) and `diluted_shares`: not compared;
  - a negative figure on either side: not compared;
  - a filing filed after `as_of`: not read;
  - the quality report shows the line, the count, and "None." with none.
- Reading rules: the module is imported only by the quality report, which no run calls; if the fingerprint test asks, the row goes under version 16 ("no run reads a different figure").
- Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green.

**Step 2. Real data.** On the restored snapshot: the check for all eight companies as of the latest ended day and on the first of every month from 2009-01 to 2026-12. Count the pairs compared and the clashes; read each clash's filing and say what it is (a mis-tag, a scale error, a rounding of a few dollars). If there are many, give the count per item and company and the five largest. `reproduce --all` to the cent.

## Results (Step 2, nov.29.2026)

On the restored snapshot `warren-20261128T052153Z`:

- Facts on the twelve items with a start date: 10,980 (10-Q 7,064, 10-K 3,761, 10-Q/A 102, 10-K/A 53). Nested pairs inside one filing, same tag and unit: 3,134 in 349 filings (Q2 in H1 1,164; Q3 in M9 1,148; Q1, Q2, Q3 and Q4 in FY 201 to 207 each, from the 10-Ks that tag their quarters).
- Clashes as of 2026-11-28, every company: none. A clash can only appear when its filing is filed and never goes away, so none on any earlier date either; the monthly sweep the plan names adds nothing.
- The closest pair is a tie, not a clash: Apple's Q3 FY2013 interest expense, 53M, equals its nine months (0001193125-13-300670, and the next year's 10-Q 0001193125-14-277160), since Apple's first bonds were issued in May 2013 and the two earlier quarters had none. Next, Johnson & Johnson and Exxon second-quarter interest at 0.76 to 0.79 of their half years. So the check reads as intended on real data and has nothing to flag today; it guards the next ingest.
- `reproduce --all`: 1850 of 1850 runs reproduce to the cent. No data was added, so no new snapshot.

## Alternatives considered

- **Run XBRL US's own DQC rules (Arelle plugin).** The rules are open (Apache 2.0) but run on the filing's XBRL instance, which Warren does not download; Warren keeps the SEC's companyfacts JSON, which has no dimensions. A sibling check on the stored facts reaches the same shape for the items Warren reads, without a new source. The SEC's companyfacts carries only facts without dimensions, so "same concept and dimensions" holds by construction.
- **A tolerance** (larger by more than, say, 0.5%). DQC_0108 has none for this shape; a filing's own figures come from one set of books, so even a small excess is a tagging fact worth reading. Every excess is listed with its share, so a reader can see a rounding at a glance. Revisited in Step 2 if rounding hits flood the list.
- **Every duration item, as DQC_0108's balance-type test does.** XBRL's balance attribute (debit or credit) is not stored, and it does not say an item cannot be negative in a sub-period (an expense can be reversed). A short list of items that cannot be negative by their nature is narrower and defensible item by item.
- **Fold it into the #646 check.** That one compares across filings, a 10-Q's year against the 10-Ks'; this one compares inside one filing, any nested pair. Different shape, one section each.

## Product impact

None. The check reads facts and prints in the fundamentals quality report; no run, note, output, code or text the app reads is added, renamed or removed. Brief questions served indirectly: Q2 (five fiscal years from the annual read), Q1 (quarterly figures), and Q3 and Q7–Q9 through the items above, since a figure under the wrong period is now listed for a person to read. Nothing for the front-end team to change.

## Files to change

`domains/fundamentals/nested_periods.py` (new), `domains/fundamentals/quality.py`, `tests/fundamentals/test_nested_periods.py` (new), this doc; `domains/analysis/reading_rules.md` only if the fingerprint test asks; on merge `docs/versions.md`, `docs/team-sync.md`. `docs/structure-guide.md` and `docs/build-plan.md` unchanged (backlog item, no decision changes).
