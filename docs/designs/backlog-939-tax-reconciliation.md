# Backlog #939: can Warren read the tax footnote that names the one-offs?

Issue: https://github.com/sonderbot-ar/warren/issues/939 (from #405) · Branch `backlog-939-tax-reconciliation`.

## Problem

#405 found tax one-offs that pass the 0%–50% year screen: Apple FY2024 (the EU State Aid charge, $10.2B), PG FY2019 (a goodwill impairment no deduction follows), Microsoft FY2015 and FY2019. No screen on the year's rate alone finds them (#405, Results). The fix the literature gives is item by item (Koller, Goedhart and Wessels, *Valuation*, the chapter on taxes: normalise from the footnote's reconciliation of the statutory to the effective rate). The issue asks, before any rule: *check tag coverage on the eight companies first*. That is this track.

## Decision

**Measure first, change nothing.** Build a read-only report that answers, for every profitable fiscal year a run would read on a date: does the reconciliation filed with the year's tax figure add up to the tax, from tags Warren can read, and which lines are tagged as one-offs? Whether a reading rule changes is decided from the results (Step 2), in a later track if at all.

## Plan

- **Step 0.** This design doc. No build plan change (a backlog item).

- **Step 1. The source side** (`domains/fundamentals/tax_reconciliation.py`, `tax_reconciliation_tags.csv`).
  - Reads every `IncomeTaxReconciliation*` and `EffectiveIncomeTaxRateReconciliation*` us-gaap fact from a company's company facts document (the EDGAR cache through `EdgarClient`, a linked successor merged in as the ingest does, #573): 10-K and 10-K/A only, full fiscal years only (350 to 380 days, so 52/53-week years count), filed on or before `as_of`. Grouped by year end, then by filing.
  - The tag table gives each tag the universe's filings use (73) its kind (amount or percent), its sign and its role. **Sign**: `debit` (a positive value raises the tax) or `credit` (it lowers it: credits, deductions, FDII, equity income). Taken from the `crdr` column of the SEC's Financial Statement and Notes tag tables (`tag.tsv` in `2018q4_notes.zip` SHA-256 `75ee3eac…`, `2024q4_notes.zip` `9170c007…`, `2026_02_notes.zip` `b136c03e…`; no tag had two balances across them). A percent tag has no balance in the taxonomy, so it takes its amount twin's (`twin:<tag>`). Six tags are set by hand and say so: two `Deductions…Percent` tags (`name`: a deduction), the three 2017 reform tags and the 2004 repatriation percent (`assumed`: debit, a charge raises the tax; none is in the three tables). **Role**: the `statutory` base line, `one_off:<kind>` for the causes the issue names (`impairment`, `settlement`, `rate_change`, `tax_reform`, `repatriation`, `disposal`), or `line`. A tag the table does not list is read with no sign, named, and never counted.
  - Tests (`tests/fundamentals/test_tax_reconciliation.py`): the table loads, signs on known tags, every percent twin agrees with its amount twin, a malformed row is refused; point in time, full years only, 10-K only, 53-week years, grouping, an unlisted tag, percent units (`pure`, and PG's `Rate`), the successor merge.

- **Step 2. The report** (`domains/analysis/tax_reconciliation.py`, command `python -m domains.analysis tax-reconciliation [--ticker T] [--as-of D]`).
  - The years, pretax and tax are the engine's own (`load_history` and `resolve`, as `tax-screen` does). The table read is the one filed with the tax figure a run reads (same accession), else the newest one for the year.
  - Per year: the statutory line plus every other line with its sign (a percent line times the year's pretax; a cause filed as both amount and percent counts once, as the amount; a parent line filed with its sub-lines counts alone when it equals their sum within `CLOSES`, else all count). The **untagged rest** is the tax less that sum, in points of pretax. Status: `closes` (rest within `CLOSES` = 0.5 points: tables round to 0.1 points or to millions), `open`, `no_statutory`, `no_table`. Loss years are listed apart (#393: no rate to reconcile).
  - Closing lists: the 10 largest rests, and every tagged one-off line of at least `LIST_FROM` = 1 point, with the year's rate less its tax line. That rate is **not** a normalised rate: a charge no deduction follows also lowered pretax income, which the line does not give back.
  - Tests (`tests/analysis/test_tax_reconciliation.py`): percent and credit arithmetic, amount over percent, nested parents both ways, unlisted tags, the 0.5-point edge on both sides, a Hypothesis property (the rest is the tax less every signed line), the one-off and its rate, the closing lists; on Test Corp, a table that closes on the run's own figures, one that does not, one filed after the date (not read, then read as the newest table), the lines and the command.
  - Exit: tests, ruff, ruff format and mypy clean; no stored row, run, number or reading rule changes.

- **Step 3. Real data.** Run on the restored snapshot as of 2016-06-30, 2019-06-30, 2024-06-30 and 2026-12-10, record the results and decide. Exit: results below, #939 closed or narrowed, follow-ups filed.

## Results (Step 3, dec.19.2026)

Snapshot `warren-20261210T104556Z`, company facts as cached in it.

- **Only 59 of 150 profitable years add up from standard tags as of 2026-12-10** (25 of 68 as of 2016, 29 of 92 as of 2019, 48 of 131 as of 2024). By company: Exxon 12 of 16, PG 12 of 19, Walmart 12 of 19, Apple 10 of 20 (every year from FY2015 but FY2024 and FY2026), Microsoft 8 of 19, Coca-Cola 3 of 19, J&J 1 of 19, Caterpillar 1 of 19. Where a company tags every line, the table closes to the tenth of a point, which also checks the sign table: a wrong sign on any material line would open it. Where it does not, ordinary years miss by 1 to 10 points: some of the company's lines are under its own (custom) tags, which company facts drop. Which lines those are is not checked here; the filings' own tables would say.
- **#939's four cases.** **PG FY2019** is tagged: `NondeductibleExpenseImpairmentLosses`, 22.8 points (the table still misses by −4.4 points). **Apple FY2024** is not: the State Aid charge is an untagged rest of +8.3 points ($10.2B on $123.5B pretax, the charge #405's analyst found), in a company whose other recent years close, so the rest *is* the charge. **Microsoft FY2015** (+20.6 points) and **FY2019** (−8.1) are untagged rests too, but Microsoft's ordinary years are open as often as not, so a rest there cannot be read as one item.
- **Tagged one-offs exist and are large** (24 lines of 1 point or more): Coca-Cola FY2017's transition tax (+52.4, filed under the 2004 repatriation tag), J&J FY2023's settlement (+22.0), PG FY2019's impairment, Walmart's disposals (Asda and Seiyu years, +6 to +7) and the 2017 reform lines.
- **A tagged one-off without its untagged partner misleads.** J&J FY2023's +22.0-point settlement sits beside a −25.3-point untagged rest. In today's window (FY2023–FY2025) taking the tagged one-offs out would move J&J's rate from 15.8% to 9.0%, further from its median own rate of 17.1% (#405), not nearer. And a line's tax effect is not the whole fix: PG FY2019 less its impairment line reads 11.9%, below PG's recent 20%, because the impairment also cut pretax income and the line does not give that back.
- **Today's windows**: no company's window rate changes with the tagged one-offs out except J&J (the wrong way, above). Apple's 18.7% (16.4% without FY2024, #405) is the case that matters, and Warren cannot read its line.

**Decision from the results. No rule change.** Item-by-item normalisation from company facts would act on J&J (wrongly) and miss Apple, the one case in today's windows. It needs every line of the table, custom tags included, and the pre-tax amount of a non-deductible charge. The SEC's Financial Statement and Notes data sets carry custom tags with their filing dates (scout #536; Warren's FSN adapter already reads them for revenue parts, #472): the next step is to keep the tax reconciliation rows from them and measure again, filed as a follow-up. #939 is narrowed to that, with this report as its yardstick: a later rule is safe only on years whose table closes.

## Alternatives considered

- **Take tagged one-offs out now, on closing years only.** It would touch PG FY2018 (rate change, 4.5 points) and Walmart's disposal years, none in today's windows, and still miss Apple FY2024; not worth a reading-rules version yet.
- **Read the untagged rest as the one-off where a company's other years close.** It finds Apple FY2024, but "the other years close" is itself a threshold with no source, and the rest mixes a missing line with a sign or a pretax base the filing set differently (Exxon FY2025's +7.1 is unexplained here). Kept as a measurement.
- **Download the us-gaap taxonomy for the signs.** `xbrl.fasb.org` is not reachable from the cloud runs; the SEC's tag tables give the same `crdr` and are a source Warren already uses.

## Files to change

`domains/fundamentals/tax_reconciliation.py` and `tax_reconciliation_tags.csv` (new), `domains/analysis/tax_reconciliation.py` (new), `domains/analysis/__main__.py` (the command), `tests/fundamentals/test_tax_reconciliation.py`, `tests/analysis/test_tax_reconciliation.py` (new), `tests/shared_kernel/test_cli_options.py` (the new `--ticker` as free text, one more dated option), and `docs/versions.md`, `docs/team-sync.md` on merge.

## Product impact

None. The report is for the engine team's measurements: no call, field, code, text or number the app reads changes, and no brief question (`docs/product/brief.md`) is served, changed or broken. The finding students may meet later is the J&J case: a footnote line taken alone can move a rate the wrong way.
