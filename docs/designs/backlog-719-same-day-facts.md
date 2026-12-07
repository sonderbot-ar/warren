# Backlog #719 items 1 and 3: one same-day filing order for the facts layer too

Issue: https://github.com/sonderbot-ar/warren/issues/719 (review of PR #718, backlog #714 item 2) · Branch `backlog-719-same-day-facts` · Version v0.10.105 when merged.

Status: In progress (dec.07.2026).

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

- `AMENDS = {"10-K/A": "10-K", "10-Q/A": "10-Q"}` and `Filing(accession_no, cik, form, filed_at, own_end)` move to the new module, with `later_same_day(filings) -> set[str]`: the accessions that are amendments filed the same day as the one original they amend. The rule is `_tiered`'s, unchanged: a day is ordered when it holds exactly one original (10-K or 10-Q) and every other filing that day amends it (same CIK, same form once amended, same own period); any other mix stays one unordered group; two amendments of one original are both later, unordered between them.
- The caller decides what a filing's *own period* is, because the two stores date their rows differently (Step 2). `revenue_parts._tiered` keeps its own (the latest revenue-row `period_end`, rounded to a month end by the FSN alike in both filings) and calls `later_same_day`; `revenue_parts.AMENDS` stays importable (same object).
- Tests: the existing revenue-parts tier tests stay unchanged and green; new unit tests of `later_same_day` (one original and its amendment; two amendments; a second original; another form; another own period; another CIK; an amendment alone; an empty list); a Hypothesis property that the result does not depend on the order the filings are given in.
- Exit: full suite and ruff green.

**Step 2. The facts layer orders by it** (`domains/fundamentals/facts.py`, `tests/fundamentals/test_facts*.py`).

- A filing's own period in `financial_facts` is the latest `period_end` among its *duration* rows (`period_start` not null). Not the latest of all rows: a filing's cover-page share count is an instant dated weeks after the period (Apple's Q1 2010 10-Q: latest row 2010-01-15, quarter end 2009-12-26), and an amendment's cover date can differ from its original's. A filing with no duration row has no own period and is never tiered (fails safe to today's order).
- `_rows_by_period` asks once per call for the filings of the company on days with more than one filing, public on `as_of` (one grouped query on `financial_facts`, by CIK: a facts query reads one CIK), passes them to `later_same_day`, and adds `tier` (1 or 0) to the main query as a column (`f.accession_no IN (…) AS tier`), so every row carries it and the rule stays in Python.
- One key, `_order(r) = (filed_at, tier, accession_no)`, replaces `(filed_at, accession_no)` in `_filing_order`, `_best_tag_rows`, the meaning-change `first` and the annual-comparison `filed` tuple. The accession number stays the last tie-break only inside a tier, where nothing orders the filings (Apple's pair above, as today).
- Effect when a day is tiered: latest mode reads the amendment's version of a period both give; first-reported mode reads the original's; a recast or a tag change found in the amendment is dated by it, after the original. That is "the newest filing wins" with the day ordered, as in revenue parts since v0.10.89.
- A test on the store (item 3): the snapshot is not in CI, so the check is a unit test that `facts` keys a same-day group by one CIK, plus the data check in *What the data holds today*, repeated in Step 3.
- Tests: a 10-K and its same-day 10-K/A that changes a value give the amendment's value in latest mode and the original's in first-reported mode, whichever accession number is higher; a 10-K/A of another fiscal year, a 10-Q beside a 10-K/A (Apple's case), or an amendment with only instant rows leave the accession order; the cover-share instant does not change the own period; an amendment on the next day is ordered by day alone; the tier is computed from filings public on `as_of` only.
- Exit: full suite and ruff green.

**Step 3. Results on the eight companies.** On the restored snapshot, `main` against this branch, as of 2026-11-30: every company's `get_reported_facts` (latest and first-reported) and `get_quarterly_facts` on every mapped item, compared; `python -m domains.analysis reproduce --all`; the count of tiered filings. Expected: none tiered, every fact identical, every run reproduces.

## Alternatives considered

- **Convert every row to a dict with a `tier` key in Python.** Same effect, but it copies every row of every query (35,000 rows in the store, read many times a run); the SQL column costs one small extra query.
- **Write the rule a second time in SQL.** No Python round trip, but two copies of one rule, which the repo's guard tests discourage (one home per rule, v0.9.1, v0.9.2).
- **Store the SEC's `period` and use it as the own period (item 2).** Stricter, and needs a migration and a reload from the FSN cache, for the revenue-parts store only (companyfacts has no `period` field per filing, only per fact `fy`/`fp`, which describe the filing and are not stored). Not now: the stand-ins fail safe, and no day needs it.
- **Order every amendment after every original that day.** Would order Apple's 2010 pair (a 10-K/A of the year and the next quarter's 10-Q) by a rule that does not hold for it: the amendment does not amend the 10-Q.

## Files to change

- `domains/fundamentals/filing_order.py` (new), `domains/fundamentals/revenue_parts.py`, `domains/fundamentals/facts.py`.
- `tests/fundamentals/test_filing_order.py` (new), a facts test file.
- `docs/team-sync.md`, `docs/versions.md`, `docs/build-plan.md` on merge.

## Product impact

None today. No call, field, code, text or number is added, renamed or removed, and no fact changes on the eight companies (Step 3). No brief question in `docs/product/brief.md` changes outcome. On a future day where a company files a 10-K or 10-Q and its own amendment, every figure, the reported-figures panel's filing and "first reported" agree with the revenue-parts box on which filing is newer.

## Results

(Step 3.)

## Review notes

(Design review.)
