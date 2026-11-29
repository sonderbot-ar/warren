# Backlog #649: a shorter period larger than the longer period it sits in, inside one filing

Issue: https://github.com/sonderbot-ar/warren/issues/649 (from the professor's review of `docs/designs/backlog-646-annual-in-10q.md`) · Branch `backlog-649-quarter-over-year` · Version v0.10.66 when merged.

Status: In progress (nov.29.2026). Steps 0 to 2 done on the branch and the design review taken (below); next, the PR and the gatekeeper.

## Problem

A flow that cannot be negative in any part of a period (revenue, cost of revenue, depreciation, capex, interest paid) adds up over time: a quarter's figure can never be larger than the year-to-date or the year that contains it. When a filing gives the shorter figure larger, one of the two carries the wrong period or the wrong value: a full-year context on a quarter's figure (the Caterpillar shape of #646, `docs/designs/backlog-646-annual-in-10q.md`, seen from the other side), a year-to-date figure tagged with the quarter's dates, or a typo in the scale. XBRL US names the check DQC_0108 ("Fact Value Consistency Over Time"): inside one filing, for the same concept and dimensions, a fact whose period lies inside a longer one must not be larger, on elements whose balance cannot be negative.

Warren's fundamentals quality report checks quarters against their year across filings (the derivation and the "quarters don't add up" line) and, since #646, a 10-Q's year against the 10-Ks'. It never checks the periods one filing gives against each other. A filing is the one place where both figures come from the same preparer on the same day, so a clash there points at the tagging, not at a restatement.

## Plan

**Step 0. This doc.**

**Step 1. The check, in the quality report.** New `domains/fundamentals/nested_periods.py`:

- `NON_NEGATIVE_ITEMS`: the mapped duration items whose figure cannot be negative in any sub-period, so the sum over time only grows: `revenue`, `cost_of_revenue`, `operating_expenses`, `depreciation_amortization`, `depreciation`, `amortization_intangibles`, `capex`, `interest_expense`, `interest_paid`, `interest_paid_on_debt`, `interest_capitalized`, `finance_lease_interest`. Two are net concepts on some companies' tags (`DepreciationAmortizationAndAccretionNet`, Apple and Walmart; `InterestPaidNet`, six of the eight): a quarter of either could in principle go negative (premium amortization, capitalised interest above cash paid), and a 10-Q giving only Q2 and H1 would then flag a correct pair; the smallest stored figures are well above zero (Apple 168M, Exxon 144M, Walmart 2,661M; analyst), so they stay, and a clash on one of them is read with that in mind. Left out: anything that can be a loss or a benefit (operating income, pretax income, tax, net income, discontinued operations, `debt_extinguishment_in_interest`, `interest_not_on_debt`), and `diluted_shares`, a weighted average, where a quarter's average can rightly exceed the year's.
- `nested_period_clashes(conn, cik, as_of)`: for every filing (accession) filed on or before `as_of`, every pair of stored fact rows on one of those items with the same tag and unit where the shorter period lies inside the longer (longer start ≤ shorter start, shorter end ≤ longer end, and the two differ), both values zero or above, and the shorter's value is larger than the longer's. Raw rows, every tag, optional items too, every form (10-K, 10-Q and amendments). One entry per pair; each carries ticker, item, tag, unit, accession, form, filed date, both periods with their stored `fiscal_year` and `fiscal_period`, both values, and the shorter's figure as a multiple of the longer's (above 1 on every clash; none when the longer is zero, printed "against zero"). Mapped items are the rows of `concept_map.csv` and `concept_map_reported.csv` (the `concepts` table); facts with no start date are not durations and are skipped. Sorted by item, filing date, accession, tag, unit, then the longer and the shorter period.
- A negative figure on one side is the sign-flip check's (#280) and is not compared.
- `QualityReport` gains `nested_clashes`, a summary line "Shorter periods larger than the longer period they sit in, inside one filing: N (informational; see below)" and a section of that name: what the check is (DQC_0108-style), why (a figure under the wrong period, or the wrong value), which items, that nothing is changed, and one line per pair with the filing's EDGAR folder (`https://www.sec.gov/Archives/edgar/data/<cik>/<accession without dashes>/`). Figures in unit `USD` in millions, or in full dollars when both round to the same millions (so a small excess shows); other units as is, with the unit. Exit code unchanged (informational).
- Point in time: only facts with `filed_at` on or before `as_of` (ISO dates, compared as text, as every fundamentals query); a clash appears when its filing is filed and never goes away (a filing does not change).
- Tests in `tests/fundamentals/test_nested_periods.py`, on the Test Corp fixture (`ingested` in `tests/fundamentals/conftest.py`) with facts added by hand:
  - the fixture alone: no clash;
  - a 10-Q whose Q3 revenue is larger than its nine-month figure: found, with both periods and the multiple;
  - a 10-K whose year is smaller than a quarter it gives: found;
  - equal figures: not found; the shorter smaller: not found;
  - the two periods in different filings: not compared;
  - another tag of the same item in the same filing: not compared; another unit: not compared;
  - a period that does not lie inside the other (Q3, July to September, against the half year, January to June): not compared;
  - an item that can be negative (operating income) and `diluted_shares`: not compared;
  - a negative figure on either side: not compared;
  - a filing filed after `as_of`: not read;
  - the quality report shows the line, the count, and "None." with none.
- Reading rules: the module is imported only by the quality report. `math_engine` imports the quality report (for `CONSISTENCY_TOLERANCE`, `math_engine.py:57`), so the new module joins the reading rules' import closure and the fingerprint moves (`c087e46f4e72`); but no run calls `nested_period_clashes`, so the row goes under version 16 ("no run reads a different figure"), added in Step 1 (`reading_rules.md`).
- Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green.

**Step 2. Real data.** On the restored snapshot: the check for all eight companies as of the latest ended day and on the first of every month from 2009-01 to 2026-12. Count the pairs compared and the clashes; read each clash's filing and say what it is (a mis-tag, a scale error, a rounding of a few dollars). If there are many, give the count per item and company and the five largest. `reproduce --all` to the cent.

## Results (Step 2, nov.29.2026)

On the restored snapshot `warren-20261128T052153Z`:

- Facts on the twelve items with a start date: 10,980 (10-Q 7,064, 10-K 3,761, 10-Q/A 102, 10-K/A 53). Nested pairs inside one filing, same tag and unit: 3,134 in 349 filings (Q2 in H1 1,164; Q3 in M9 1,148; Q1, Q2, Q3 and Q4 in FY 201 to 207 each, from the 10-Ks that tag their quarters).
- Clashes as of 2026-11-28, every company: none. A clash can only appear when its filing is filed and never goes away, so none on any earlier date either; the monthly sweep the plan names adds nothing.
- The closest pair is a tie, not a clash: Apple's Q3 FY2013 interest expense, 53M, equals its nine months (`InterestExpenseDebt` in 0001193125-13-300670, and `InterestExpense` in the next year's 10-Q 0001193125-14-277160; closest by the multiple), since Apple's first bonds were issued in May 2013 and the two earlier quarters had none. Next, Johnson & Johnson and Exxon second-quarter interest at 0.76 to 0.79 of their half years. (H1 is the six months to date, M9 the nine months, FY the year, as `fiscal_period` stores them.) Negative figures on the twelve items: only Caterpillar's cost of goods sold in one 10-Q/A (0000018230-09-000331), every sign flipped; those pairs are counted above but skipped, and their absolute values nest correctly (analyst). So the check reads as intended on real data and has nothing to flag today; it guards the next ingest.
- `reproduce --all`: 1850 of 1850 runs reproduce to the cent. No data was added, so no new snapshot.

## Design review (nov.29.2026)

- **Explainer.** Two blockers, both doc gaps, fixed: the reading-rules row exists and why the fingerprint moved (`math_engine` imports the quality report), and the not-inside test example (Q3 against January to June). Taken from its guesses: the sort keys, the map and the skipped instants, the `USD` unit and the full-dollar print, the multiple and its "against zero", the EDGAR link pattern, `filed_at` compared as ISO text, the fixture's name, a link to the #646 doc, the H1, M9 and FY shorthand, that negative pairs are counted but skipped, the brief linked. Not taken: a threshold for "flood" (no clash at all today; a tolerance is named as the next change); the restore and reproduce checks are CLAUDE.md's standing ones.
- **Analyst, GO.** Every Step 2 number re-run on the database and matched; the item list checked concept by concept, none missing. Taken: net concepts named with their risk, the tags in the Apple tie, Caterpillar's flipped 10-Q/A. Filed: compare absolute values when both sides are negative (a backlog idea).
- **Professor, NO-GO then GO on the fixes.** Two doc errors about DQC_0108, read from the rule's source: it has a `decimals` tolerance, and it selects a curated non-negative element list, not by balance type; both fixed in Alternatives, with why Warren keeps no tolerance (companyfacts has no `decimals`). Taken: one word, the multiple; the rule's own exclusions. Filed as ideas: cite Regulation S-X 10-01(c)(2) and the former S-K Item 302(a) as where the pairs come from, once the sources can be checked; the Apple tie as the lesson's example (taken on the desk).
- **Front-end lead.** "None" holds (the app imports only `domains.analysis.dcf` from the engine). Taken: Q1 first, Q4 and Q5 added, the items named in place of "the items above".

## Alternatives considered

- **Run XBRL US's own DQC rules (Arelle plugin).** The rules are open (Apache 2.0) but run on the filing's XBRL instance, which Warren does not download; Warren keeps the SEC's companyfacts JSON, which has no dimensions. A sibling check on the stored facts reaches the same shape for the items Warren reads, without a new source. The SEC's companyfacts carries only facts without dimensions, so "same concept and dimensions" holds by construction.
- **A tolerance.** DQC_0108 allows one from the facts' `decimals` (`tolerance_for_decimals($fact1, $large, 2)` in both assertions of `DQC_0108.xule`, professor), and flags only a shorter fact above zero. Warren cannot reproduce it: companyfacts carries no `decimals`. So Warren has none: a filing's own figures come from one set of books, every excess is listed with its multiple, and one within a million is printed in full dollars, so a rounding shows at a glance. Step 2 found no clash at all, rounding or not; if roundings ever crowd the list, a tolerance is the next change.
- **Every duration item.** DQC_0108 does not take every element: it takes a curated list of monetary duration elements that cannot be negative (`$MONETARY_NON_NEGS`, `$NON_DIMENSIONAL_NON_NEGS`), drops names with "average", "maximum" or "minimum", and excludes a few by name (capital expenditures incurred but not yet paid, construction in progress incurred but not paid, unrealised equity gains and losses, `LeaseCost`). Warren does the same on its own items: a short list, defensible item by item, with the average left out as the rule leaves averages out. Whether each of the twelve items' tags is on XBRL US's list is not checked here (the list is built from the taxonomy on xbrl.us, which this cloud session cannot reach); none is on the rule's exclusions (`finance_lease_interest` is `FinanceLeaseInterestExpense`, not `LeaseCost`).
- **Fold it into the #646 check.** That one compares across filings, a 10-Q's year against the 10-Ks'; this one compares inside one filing, any nested pair. Different shape, one section each.

## Product impact

None. The check reads facts and prints in the fundamentals quality report; no run, note, output, code or text the app reads is added, renamed or removed. Brief questions (`docs/product/brief.md`) served indirectly: Q1 first (a fourth quarter Warren derives as the year less the first nine months, as Apple's, is wrong if the nine months sit under the wrong period), Q2 (five fiscal years from the annual read), Q3 and Q7–Q9 through revenue, capex, depreciation and amortization, Q4 through interest expense (the cost of debt), and Q5 through quarterly revenue (the forecast's base), since a figure under the wrong period is now listed for a person to read. Nothing for the front-end team to change.

## Files to change

`domains/fundamentals/nested_periods.py` (new), `domains/fundamentals/quality.py`, `tests/fundamentals/test_nested_periods.py` (new), this doc; `domains/analysis/reading_rules.md` only if the fingerprint test asks; on merge `docs/versions.md`, `docs/team-sync.md`. `docs/structure-guide.md` and `docs/build-plan.md` unchanged (backlog item, no decision changes).
