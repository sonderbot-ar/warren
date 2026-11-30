# Backlog #648: leave a quarterly filing's full-year figure out of every read

Issue: https://github.com/sonderbot-ar/warren/issues/648 (from the analyst's review of #646) · Branch `backlog-648-quarterly-annual-out` · Version v0.10.67 when merged.

Status: Done (nov.29.2026). Merged as v0.10.67, merge commit `ffb0552` (PR #656), after CI green and a gatekeeper GO. Steps 0 to 3 done, results below.

## Problem

A 10-Q gives the quarter, the year to date and their comparatives (Regulation S-X Rule 10-01(c)). A year's flow figure is filed in the 10-K. Yet the facts layer reads a 10-Q fact dated over a whole fiscal year like any other version of that year:

- Caterpillar's Q1 2011 10-Q (0001104659-11-027403, filed 2011-05-09) tags amortization of intangibles of 15M over 2010-01-01 to 2010-12-31, against 76M in all three 10-Ks that give FY2010 (backlog #646: most likely the Q1 2010 comparative under a full-year context).
- The annual read keeps 76M only by a tie-break: the FY2010 10-K dates its year from 2009-12-31, so the two are different periods, and `_one_per_period` (`domains/fundamentals/facts.py`, strict `>`) keeps the first of two facts with one end date after `sorted(periods)`.
- Had the 10-Q used the 10-K's exact dates, it would have been the newest version of the year in `latest` mode from 2011-05-09 to 2012-02-21, and the quarterly read would have derived Q4 2010 as 15 − 52 = −37M, a negative amortization.

So the exposure is the selection rule, not today's numbers: one bad tag on the 10-K's own dates would reach a run's rows. (52M is Caterpillar's nine months of 2010 amortization from its Q3 2010 10-Q; 2012-02-21 is the FY2011 10-K's filing date, from when that 10-K gives 76M on the 10-Q's own dates. "Most likely Q1 2010's" is #646's reading of the 10-Q, not checked against its text.)

Terms: the facts layer has two modes, `latest` (the newest version of a period public by the date) and `first_reported` (the first), and three frequencies: `reported` (every period as filed, the "as-filed read", what `get_reported_facts` returns), `annual` (fiscal years) and `quarterly` (Q1 to Q4, deriving the missing ones). `fiscal_period` is Warren's label for a fact's own dates (`ingest.label_fact`): `FY` is a duration of about a year ending at a fiscal year end, whatever the filing.

## Plan

**Step 0. This doc.**

**Step 1. The rule.** In `domains/fundamentals/facts.py`:

- `QUARTERLY_FORMS = ("10-Q", "10-Q/A")` and `is_quarterly_annual(row)`: the row's form is one of them, its `fiscal_period` is `FY` and it has a `period_start` (a duration; balance-sheet facts are kept, because a 10-Q's balance sheet gives the last year end as its comparative).
- `_rows_by_period` skips such rows, beside the parts-as-whole skip (#322), so every selection, derivation and check reads the same rows: the annual, quarterly and as-filed (`reported`) reads, both modes, and every audit built on `_rows_by_period` (sign flips, meaning changes, recasts, same-filing comparisons). `keep_quarterly_annuals=True` keeps them.
- `skipped_quarterly_annuals(conn, cik, names, as_of)`: the left-out figures as facts, one per row, by item, period and filing, point in time.
- The #646 quality report section ("Annual figures in quarterly filings") keeps listing every such figure from the stored rows and now says each is left out of every read since #648; `quarterly_annuals.py`'s docstring says the same.
- `READING_RULES_VERSION` 16 → 17, with its row in `domains/analysis/reading_rules.md`: a 10-Q year on a 10-K's own dates would have been the newest version, so the change can change what a run reads.
- Tests, `tests/fundamentals/test_quarterly_annual_out.py`, on the Test Corp fixture (FY2024 revenue 460, Q1–Q3 100, 110, 120, Q4 derived 130), with a 10-Q fact of 15 added by hand:
  - on the 10-K's own dates and filed after it: the annual, quarterly and as-filed reads, in both modes, equal the reads without it (six cases); before the rule the three `latest` reads changed;
  - the annual figure stays 460 and Q4 130, not 15 − 330;
  - a day off the 10-K's dates (a period of its own): no period added to the as-filed read in either mode;
  - a 10-Q/A is left out too; a 10-K/A is still read (470 replaces 460) and nothing is listed;
  - a 10-Q's quarters are still read; a 10-Q's year-end balance is still read;
  - the left-out figure is listed only once its 10-Q is filed by the date, with its item, year, value, filing and date; the fixture alone lists nothing.
  - a period only a 10-Q gave (its own dates), then a later 10-K on the same dates: the as-filed `first_reported` read gives the 10-K's figure, and before the 10-K the period is not read (analyst, Caterpillar's one real change).
- Checked: seven of the new tests fail without the rule (the three `latest` reads, the 10-K figure, the own-dates period, the period only a 10-Q gave, the 10-Q/A; corrected after the gatekeeper ran it: the listing test passes either way, since `skipped_quarterly_annuals` filters on the rule itself); the `first_reported` ones pass either way, as they should (the first version is the 10-K's).
- Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green.

**Step 2. Real data.** On the restored snapshot `warren-20261128T052153Z`:

- Count every 10-Q and 10-Q/A `FY` duration fact in `financial_facts`, mapped or not (expected: one, Caterpillar's).
- Every read of every mapped item of Caterpillar, three frequencies and two modes, with the rule on and off, on the first of every month from 2011-05 to 2026-11 and on 2026-11-28; every difference named.
- The reported view (`python -m domains.analysis reported --json`) of Caterpillar FY2010, FY2010Q4 and FY2011Q1 on 2011-06-01, 2012-03-01 and 2026-11-28, with the rule on and off.
- `reproduce --all --rebuild` before (main) and after (this branch): every stored run rebuilds the same.

**Step 3. Fresh runs.** Version 17 makes every company-date's newest baseline "read under older rules" (`fresh_runs.py`). `python -m domains.analysis fresh-runs` builds one new baseline for each under v17, so the app's default run (the newest baseline of a date) is today's reading; each new run's assumptions, outputs and notes must equal those of the v16 run it follows (its predecessor). Any difference stops the merge: it means a path the rule reaches that Step 2 missed, to be explained here and, if a line or note the app shows moves, a coded note first (front-end lead). Then `reproduce --all` and a new snapshot.

## Results (nov.29.2026)

On the restored snapshot `warren-20261128T052153Z`:

**Step 2.**

- 10-Q and 10-Q/A facts with `fiscal_period = 'FY'` and a start date, mapped or not: 1, Caterpillar's `AmortizationOfIntangibleAssets` of 15M over 2010-01-01 to 2010-12-31 (0001104659-11-027403). By form, `FY` durations are 6,339 in 10-Ks, 102 in 10-K/As, that one in a 10-Q, none in a 10-Q/A. 10-Q `FY` instants (3,424, and 31 in 10-Q/As) are kept.
- Every read of every Caterpillar item, three frequencies by two modes, on 188 dates (the first of every month from 2011-05 to 2026-11, and 2026-11-28), rule on and off: the annual and quarterly reads are the same on every date. The as-filed read of `amortization_intangibles` differs on every date from 2011-06-01, and nothing else: in both modes the 15M period is gone until the FY2011 10-K (2012-02-21); from then, in `latest` mode the period reads the 10-K's 76M either way, and in `first_reported` mode its first version is now the 10-K's 76M (0001104659-12-011331) instead of the 10-Q's 15M.
- The reported view (`reported --json`) of Caterpillar FY2010, FY2010Q4 and FY2011Q1 on 2011-06-01, 2012-03-01 and 2026-11-28: byte for byte the same with the rule on and off.
- `reproduce --all --rebuild`: on main, 1850 of 1850 reproduce to the cent and 1637 rebuild to identical rows; on this branch the same 1850 and the same 1637, line for line, the only difference being the rules version each line names (v16 or v17). The 213 that do not rebuild identically are runs made under older rules, as before.

**Step 3.**

- `fresh-runs`: 914 of 914 company-dates got a v17 baseline (4 minutes). Against the v16 run each one follows: every assumption's value and source, every method text, every output and every run note the same, on 914 of 914.
- `reproduce --all`: 2764 of 2764 runs reproduce to the cent.
- New snapshot saved to the project's shared folder.

So no line, run row, chart point or note changes; the front-end lead's condition for no coded note holds.

## Design review (nov.29.2026)

Run after Steps 0 to 2 were built on the branch and before the PR, so a finding could still change them.

- **Explainer.** No contradiction with the code. Taken: the Results below (they were blank at review); the source of the 52M and the 2012-02-21 date; the modes and frequencies defined once (Problem); "most likely" marked as #646's reading; Step 3's failure path (below). On point in time: the quality report section is bounded by the report's `as_of` like every section (`annual_figures_in_quarterly_filings(conn, cik, as_of)`), and `skipped_quarterly_annuals` takes `as_of`; no analysis reads either.
- **Analyst, GO.** A practitioner never takes a year's flow from a 10-Q; recast years come in an 8-K or the next 10-K. On the snapshot: 10-Q `FY` durations 1, 10-Q/A 0; 10-Q `FY` instants 3,424 and 10-Q/A 31, all kept; no restated year exists only in a 10-Q. Rule on and off, Caterpillar's annual and quarterly amortization are unchanged; the as-filed read is the one change, as the reading-rules row says. `get_reported_facts` has no caller outside `facts.py` and tests, and runs start at 2019, so the Product impact holds. Taken: a test of the one real change (above). Filed as backlog: three direct `financial_facts` reads outside the facts layer that would still see a 10-Q year (none computes a value), and a test for a 10-Q year whose end Warren cannot place.
- **Professor, GO.** S-X 10-01(c) is the right paragraph (cited from memory; the rule text was not reachable from the run). Taken: the comment at `QUARTERLY_FORMS` now says the twelve months to the quarter a 10-Q may give (10-01(c)(2)) end mid-year, are skipped at ingest, and never meet this rule. Ideas: the literature on XBRL context errors in the lesson; a coded note only if a left-out figure ever becomes a line's.
- **Front-end lead, OK.** No note now is accepted, on the condition that Step 2 or 3 finds no difference in a line, run row or chart point (it found none; Results). Taken: Q1 and Q10 named in Product impact. Brief edits listed there, made by the front-end team after the merge.

**Gatekeeper, GO** (PR #656). 3,167 passed, 10 skipped, ruff clean, CI green; with the skip turned off, 7 of the 15 new tests fail (list above corrected). Ideas: the 10-Q/A test checks only the `latest` annual read (added to #655).

## Alternatives considered

- **Leave it at the tie-break.** Today's numbers are right, but by the order two dates sort in. One 10-Q year on the 10-K's own dates would win in `latest` mode, so the rule should say what a 10-Q is for.
- **Leave the figure out only when it is far from the 10-Ks' (#646's band).** Keeps a 10-Q that repeats last year's total. But such a figure adds nothing the 10-K doesn't give, and a figure near the 10-K's could still be a half-year or nine months under a year's dates (about 0.5 and 0.75, inside the band); a rule by form is simpler and needs no threshold.
- **Only in the annual read.** The quarterly read derives Q4 from the same year, and the as-filed read is what the reported view and a run must agree on (#290); leaving it out where the rows are read keeps all three on one set of rows, as the parts-as-whole skip does.
- **Use the filing's own period focus (DEI `DocumentFiscalPeriodFocus`).** Warren stores the form, which says the same for 10-Q and 10-K; a 10-KT (transition report) is not in the universe's forms today (the schema allows only 10-K, 10-Q and their amendments).
- **A coded note on every line that rests on a left-out figure.** The front-end lead asked for one if a figure is ever skipped this way. On today's data no line, ratio, run row or chart point rests on the left-out figure (Step 2), so a note would never fire; see Product impact.

## Product impact

Brief questions served: Q1 (a derived fourth quarter and the side panel's notes rest on the year it is derived from), Q2 (five fiscal years from the annual read), Q10 (Microsoft's revenue and margins by year), Q3 and Q7–Q9 through D&A (amortization is a fallback beside depreciation; Q7 is the Caterpillar question), and every question that reads a year's flow, since a year can no longer come from a quarterly filing. Nothing in the app changes on today's data: no line, ratio, run row, chart point, note, code, param or text is added, renamed or removed.

Reading rules go to 17, so `docs/product/brief.md` needs (front-end lead): line 105, "17 since v0.10.67 (16 in v0.10.54, 15 in v0.10.34, …"; line 192, "reading rules 12 to 17"; and the version roll-up can cite v0.10.67 as a reading change with no screen change. After Step 3, every date's newest baseline is a v17 run with the same rows as before, so `run_read_differently` stays closed on default runs.

On a coded note: no figure the app shows is left out today, so none is added; a figure skipped this way that would have been a line's figure is listed in the quality report. If a future ingest brings a 10-Q year on a 10-K's own dates that would have been chosen, `skipped_quarterly_annuals` is the hook for a note like `misdated_fact_left_out`, filed as a backlog item for the front-end to word.

## Files to change

`domains/fundamentals/facts.py`, `domains/fundamentals/quality.py`, `domains/fundamentals/quarterly_annuals.py` (docstring), `domains/analysis/reading_rules.py`, `domains/analysis/reading_rules.md`, `tests/fundamentals/test_quarterly_annual_out.py` (new), this doc; on merge `docs/versions.md`, `docs/team-sync.md`. `docs/structure-guide.md` and `docs/build-plan.md` unchanged (a backlog item; no decision changes).
