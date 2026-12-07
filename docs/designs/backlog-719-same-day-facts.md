# Backlog #719 items 1 and 3: one same-day filing order for the facts layer too

Issue: https://github.com/sonderbot-ar/warren/issues/719 (review of PR #718, backlog #714 item 2) · Branch `backlog-719-same-day-facts` · Version v0.10.105 when merged.

Status: Done (dec.07.2026). Merged as v0.10.105 (PR #764, merge `672b6cc`); gatekeeper GO; CI green. Follow-up #765; #719 items 2 and 4 stay open.

## Problem

Since v0.10.89 (#714 item 2), the revenue-parts layer orders two filings a company made on one day in one case only: an amendment comes after the one original it amends that day (Exchange Act Rule 12b-15; the SEC's `filed` date carries no time, and accession numbers come from the filer agent's sequence, not the SEC's clock, #711). The rule lives in `revenue_parts._tiered`.

The facts layer (`domains/fundamentals/facts.py`), which feeds every valuation, still orders same-day filings by `(filed_at, accession_no)`: in `_filing_order` (first-reported mode, recasts), `_best_tag_rows` (the newest version in latest mode), the first filing of a tag that changed meaning, and the annual comparison pairs. So two layers answer "which filing is newer" differently, and the facts layer's answer on a same-day pair is the accession number, the order #711 called unsupported (gatekeeper A on PR #718).

Item 3 asks to check that a joint filing under two CIKs (Exxon's Q2 2026 10-Q, filed by the old and the new registrant) is stored once, so it is never two filings on one day.

Items 2 (store the SEC's `period`, `fy`, `fp`) and 4 (a lesson on how EDGAR dates filings, front-end) are not taken here; see *Alternatives*.

## What the data holds today

On the snapshot of dec.01.2026 (restored this run), `financial_facts` holds 562 filings (137 10-K, 3 10-K/A, 416 10-Q, 6 10-Q/A). Exactly one company-day holds two: Apple, 2010-01-25, a 10-K/A of fiscal 2009 (the revenue-recognition restatement) and the 10-Q of Q1 fiscal 2010. That pair is not an amendment beside its original (the forms differ), so it stays unordered under the rule, and the six periods both filings give carry the same value in both. So this is hardening: no output should change, and Step 3 checks that.

Item 3, checked on the same snapshot: no accession number is stored under two CIKs in `financial_facts` or `revenue_part_facts`. Exxon's Q2 2026 10-Q (0000034088-26-000093) is in the SEC's companyfacts only under the successor (CIK 0002115436, 269 facts, none under 0000034088) and is stored once in `revenue_part_facts`, under 0000034088. Nothing to change; the check becomes a test on the store (Step 2).

## Plan

**Step 0. This doc.**

**Step 1. The rule in one home** (`domains/fundamentals/filing_order.py`, new; `domains/fundamentals/revenue_parts.py`; tests in `tests/fundamentals/test_filing_order.py`).

- `AMENDS = {"10-K/A": "10-K", "10-Q/A": "10-Q"}` and `Filing(accession_no, cik, form, filed_at, own)` move to the new module, with `later_same_day(filings) -> set[str]`: the accessions that are amendments filed the same day as the one original they amend. The rule is `_tiered`'s, unchanged: a day is ordered when it holds exactly one original (10-K or 10-Q) and every other filing that day amends it (same CIK, same form once amended, same own period, which must be known); any other mix stays one unordered group; two amendments of one original are both later, unordered between them.
- The caller decides what a filing's *own period* is, because the two stores date their rows differently (Step 2). `own` is any value the store can compare for equality, or None when unknown, and a filing with None is never ordered against another (it is still counted on its day, so a day holding it beside an original and an amendment stays unordered: fail safe). `revenue_parts._tiered` keeps its own (the latest revenue-row `period_end`, rounded to a month end by the FSN alike in both filings) and calls `later_same_day`; no output of revenue parts changes. Nothing outside `revenue_parts` imported `AMENDS`, so it simply moves.
- Tests: the existing revenue-parts tier tests stay unchanged and green; new unit tests of `later_same_day` (one original and its amendment; two amendments; a second original; another form; another own period; another CIK; an amendment alone; an empty list); a Hypothesis property that the result does not depend on the order the filings are given in.
- Exit: full suite and ruff green.

**Step 2. The facts layer orders by it** (`domains/fundamentals/facts.py`, `tests/fundamentals/test_same_day_facts.py`).

- A filing's own period in the facts store is the SEC's fiscal year and period for the filing (`filing_labels.filed_fiscal_year`, `filed_fiscal_period`: the `fy`/`fp` every fact of the filing carries in companyfacts, stored at ingest for all 562 filings). An amendment states the year and period it amends, so this is the key a practitioner would pair on (analyst, design review). It also covers filings the latest-duration-end stand-in of the first draft missed: Coca-Cola's 10-Q/A of 2024-05-30 has no duration row (`filing_labels.period_end` null) but fy 2024, fp Q1. A filing with no label row, or no fy/fp, has no own period and is never tiered. The SEC's `fy` can disagree with Warren's fiscal year (Walmart's 10-Q/A of 2013-10-21: fy 2013, Warren's 2014), but an original and its amendment carry the filer's own values alike, so the pair still matches; Warren's own label is not used because it is derived from the period end and is null when that is.
- `_rows_by_period` asks once per call for the filings of the company on days with more than one filing, public on `as_of`, and passes them to `later_same_day`, and adds `tier` (1 or 0) to the main query as a column (`f.accession_no IN (…) AS tier`), so every row carries it and the rule stays in Python.
- That query reads `filing_labels` (one row per filing), not `financial_facts`: a first draft grouped `financial_facts` and made the facts reads about 40% slower on the eight companies (3.0 s to 4.2 s for every item, mode and note); on the labels it costs nothing measurable (3.2 s). Ingest writes a label for every 10-K, 10-Q or amendment in a company's companyfacts, a superset of the filings `financial_facts` holds (0 filings without a label on the snapshot; a test checks it after ingest), so no filing of a day is missed. By CIK, as every facts query is: Exxon's successor filings are stored, and labelled, under its old CIK, so a day is never split across two.
- One key, `facts._order(row) = (filed_at, tier, accession_no)` on a database row (a sibling of `revenue_parts._order`, which takes that store's `Row`), replaces `(filed_at, accession_no)` in the four places that choose which filing's figure is read or which filing comes first: `_filing_order` (first-reported mode, recasts), `_best_tag_rows` (latest mode), the meaning-change `first` and the annual-comparison `filed` tuple. The accession number stays the last tie-break only inside a tier, where nothing orders the filings (Apple's pair above, as today).
- **Not in this item (explainer 2, analyst blocker 2):** places that compare filings by date alone or sort finished notes. `side_of_recast` (`d >= recast.filed_at`), `version_dates` (a set of dates), `_Basis.place` and `_vintage` (dates), and the sorts of `MeaningChange` and `Recast` lists (`(filed_at, accession_no)`, lines 488, 533, 670) treat two filings of one day as one moment, today and after this change alike. On a tiered day, a first-reported figure from the original next to a recast filed in its same-day amendment would read "after" the recast instead of "before". Carrying a tier on `Fact`, `Recast` and `MeaningChange` touches the schema the app reads; it needs no such day to exist yet (none does), so it is filed as a follow-up, and a test pins today's same-day reading of `side_of_recast` so the follow-up changes it on purpose.
- Effect when a day is tiered: latest mode reads the amendment's version of a period both give; first-reported mode reads the original's; a recast or a tag change found in the amendment is dated by it, after the original. That is "the newest filing wins" with the day ordered, as in revenue parts since v0.10.89.
- Item 3 is a data check, not code: the snapshot is not in CI, so it is the query in *What the data holds today*, repeated in Step 3 (no accession under two CIKs in either store).
- Tests: a 10-K and its same-day 10-K/A that changes a value give the amendment's value in latest mode and the original's in first-reported mode, whichever accession number is higher; the same for a 10-Q and 10-Q/A; a 10-K/A of another fiscal year, a 10-Q beside a 10-K/A (Apple's case), or a filing with no label row leave the accession order; a 10-K/A whose cover date differs from its original's (Procter & Gamble's 10-K/A of 2020-08-07: latest row 2020-07-31, year end 2020-06-30) is still paired; the annual comparison and first-reported mode follow the tier; the tier is computed from filings public on `as_of` only; `side_of_recast` on a same-day pair reads "after" (pinned, see above).
- Exit: full suite and ruff green.

- The reading rules' version goes from 17 to 18 (`domains/analysis/reading_rules.md`): the change can make a run read a different figure on such a day, though none exists. Every stored run then counts as made under older rules, so the app and the pipeline build a fresh run the next time one is asked for, as after every earlier version.

**Step 3. Results on the eight companies** (Apple, Microsoft, Walmart, Coca-Cola, Procter & Gamble, Johnson & Johnson, Exxon Mobil, Caterpillar). On the restored snapshot, `main` against this branch, as of 2026-11-30: every company's `get_reported_facts` (latest and first-reported), `get_quarterly_facts`, `find_recasts` and `tag_meaning_changes` on every mapped item, compared (analyst suggestion 2); `python -m domains.analysis reproduce --all`; the count of tiered filings. Expected: none tiered, every output identical, every run reproduces.

## Alternatives considered

- **Convert every row to a dict with a `tier` key in Python.** Same effect, but it copies every row of every query (35,000 rows in the store, read many times a run); the SQL column costs one small extra query.
- **Write the rule a second time in SQL.** No Python round trip, but two copies of one rule, which the repo's guard tests discourage (one home per rule, v0.9.1, v0.9.2).
- **The latest duration `period_end` as the facts store's own period** (first draft). Equal to `filing_labels.period_end` on all 562 filings (analyst), but null for a filing with no duration row (Coca-Cola's 10-Q/A of 2024-05-30), where `fy`/`fp` are known. Dropped for the SEC's `fy`/`fp`.
- **Store the SEC's `period` for the revenue-parts store (item 2).** Needs a migration and a reload from the FSN cache. Not now: that store's stand-in fails safe, and no day needs it.
- **The SEC's acceptance time (professor).** The Financial Statement data sets carry `accepted` (date and time), which would order every same-day pair, including two amendments of one original. companyfacts, which feeds this store, has no acceptance time, and the revenue-parts store would need every FSN zip downloaded again (#714 item 3, still open). Note the SEC counts a filing accepted after 5:30 pm as filed the next business day, so `accepted` and `filed` can disagree; an order by `accepted` would have to be applied within a filing date, never across.
- **Order every amendment after every original that day.** Would order Apple's 2010 pair (a 10-K/A of the year and the next quarter's 10-Q) by a rule that does not hold for it: the amendment does not amend the 10-Q.

## Files to change

- `domains/fundamentals/filing_order.py` (new), `domains/fundamentals/revenue_parts.py`, `domains/fundamentals/facts.py`.
- `tests/fundamentals/test_filing_order.py` and `tests/fundamentals/test_same_day_facts.py` (new).
- `docs/team-sync.md`, `docs/versions.md`, `docs/build-plan.md` on merge.

## Product impact

None today. No call, field, code, text or number is added, renamed or removed, and no fact changes on the eight companies (Step 3). No brief question in `docs/product/brief.md` changes outcome. On a future day where a company files a 10-K or 10-Q and its own amendment the same day, every figure (Q1–Q5's reported lines and the valuation's inputs) reads the amendment as the newer filing and "first reported" reads the original, by the same rule the revenue-parts box uses since v0.10.89. Each store pairs the two filings on its own record of the period, so on an odd filing one store could pair and the other not; both then fall back to today's order, never to a wrong one.

## Results

On the snapshot of dec.01.2026 (restored this run), as of 2026-11-30, `main` against this branch:

- **Every output identical on all eight companies**: `get_reported_facts` (latest and first-reported) and `get_facts` (quarterly and annual) on every mapped item, `item_recasts` and `same_filing_annual_comparisons` on every item, and `tag_meaning_changes`; 2.6 MB to 3.3 MB of output per company, the same SHA-256 on both sides.
- **No filing is tiered**: the facts store's one same-day pair (Apple, 2010-01-25) is a 10-K/A beside a 10-Q, so it keeps the accession order; the six periods both give carry the same value in both (current assets, two available-for-sale lines, cash at two dates, current liabilities).
- `reproduce --all --rebuild`: **2,764 of 2,764 runs reproduce to the cent**; 2,551 rebuild to identical rows, including all 914 runs made under rules v17. The other 213 were made under rules older than v17 (212 with none recorded, one v11), whose rows are expected to differ (`older_rules`).
- Speed: the facts reads take 3.2 s on the branch against 3.0–3.3 s on `main` for the whole comparison.
- Item 3: no accession number under two CIKs in `financial_facts` or `revenue_part_facts` (*What the data holds today*).

## Review notes

(Design review, dec.07.2026. Each reviewer saw only this doc and the code.)

- **Explainer**, 2 blockers. 1: the two stores' own periods differ, so "agree on which filing is newer" was unproven: they share the rule, not the key; Product impact now says the rule is shared and each store pairs on its own period. 2: other `(filed_at, accession_no)` sites: now listed as out of this item, with the reason and a pinning test. Minor gaps fixed: what a filing with no own period does to its day, the eight companies named, item 3 as a data check.
- **Analyst**, CHANGES, both taken. Blocker 1: per-filing `fy`/`fp` are stored (`filing_labels`, `domains/fundamentals/ingest.py:266`), and the doc said otherwise; the own period is now the SEC's `fy`/`fp`. Blocker 2: date-only comparisons downstream (`side_of_recast`, `version_dates`, `_Basis`) are listed out of scope with a test pinning today's same-day reading, and a follow-up issue. Suggestions taken: the P&G cover-date test, and diffing recasts and meaning changes in Step 3. Data claims checked against the store: 562 filings, one same-day pair.
- **Gatekeeper** (PR #764), GO, no blockers (3,698 passed, 10 skipped; ruff clean): the code matches the doc, the tier reads only filings public on `as_of`, the reading-rules rows match each commit's fingerprint, and ingest writes a label for every filing in the facts (0 gaps on the snapshot). Ideas: a dropped filing keeps its facts but loses its label (filed with the downstream tiers as #765); the test file's name in this doc (fixed).
- **Professor**, GO. Taken: the acceptance time and the 5:30 pm cut-off in *Alternatives*. Not taken: a published point-in-time precedent for first-reported vs latest (Warren's two modes predate this item, M1; nothing here changes them). Idea for item 4's lesson: Apple's 2010-01-25 pair as the worked example.
