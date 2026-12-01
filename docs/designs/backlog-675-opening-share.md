# Backlog #675 items 1 and 2: tell an adoption day from a balance sheet recorded a day early

Issue: https://github.com/sonderbot-ar/warren/issues/675 (items 1 and 2, from the design review of #671 item 2) · Branch `backlog-675-opening-share` · Version v0.10.75 when merged.

Status: In progress (dec.01.2026).

## Problem

v0.10.74 (#671 item 2) made `fundamentals ingest` warn when more than 4 distinct mapped tags on one date are read as opening balances (`domains/fundamentals/ingest.py`, `crowded_openings`, `CROWDED_OPENING_CONCEPTS = 4`). The warning is for one failure: a period that ended on the first of a month (X) recorded in the filing calendar a day early (X-1), so the whole balance sheet dated X is stored without a label.

Two weaknesses came out of its review (#675):

1. **A transition table would warn falsely (item 1, analyst).** A count cannot tell a whole balance sheet from a filing that tags its adoption-day transition table line by line. Caterpillar's 10-Qs tag 13 us-gaap balances on its ASC 606 day (2018-01-01) and 10 on its ASC 842 day (2019-01-01). None is mapped today; mapped later, they would warn.
2. **The margin is thin (item 2, analyst).** The 21 first-of-month period ends stored today hold 6 to 12 mapped tags, 2 above the limit. Adding a tag to the map moves both sides.

The day before tells the two apart. On an adoption day, the day before is a real year end, so it holds the company's whole balance sheet and the transition table restates part of it. In the failure, the day before (X-1) is a date no filing reports anything on: the balance sheet is on X.

Measured on the snapshot of nov.30.2026 (`warren-20261130T202325Z`), from the cached company facts, us-gaap instant facts in 10-Q and 10-K filings, all filings together (scratch script, not committed):

| Date | What it is | Mapped tags on it | Mapped tags the day before | All us-gaap tags on it | All us-gaap tags the day before |
|---|---|---|---|---|---|
| CAT 2018-01-01 | ASC 606 adoption | 0 | 7 | 13 | 160 (11 of the 13 among them) |
| CAT 2019-01-01 | ASC 842 adoption | 0 | 7 | 10 | 189 (9 of the 10) |
| XOM 2019-01-01 | ASC 842 adoption | 1 | 12 | 3 | 92 |
| MSFT 2016-07-01, WMT 2018-02-01, KO 2017-04-01, CAT 2017-01-01, 2018-07-01, 2020-01-01, 2022-10-01 | other first-of-month dates after an own end | 0 | 4 to 11 | 1 to 3 | 63 to 169 |
| AAPL 4, KO 8, JNJ 9 first-of-month own ends, each read as if recorded a day early | the failure | 7 to 13 | 0 | 50 to 153 | 0 (JNJ 2023-09-30: 1) |

On every adoption day the day before holds at least 12 times as many tags as the date itself (all us-gaap: 160 against 13, 189 against 10, 92 against 3); in every simulated failure the day before holds no mapped tag.

## Plan

**Step 0. This doc.**

**Step 1. Compare with the day before** (`domains/fundamentals/ingest.py`, `domains/fundamentals/__main__.py` unchanged):

- `IngestResult.instant_concepts`: for every instant date (ISO string), the set of mapped us-gaap tags seen on it, counted the same way as `opening_concepts` (before the duplicate check, `dei` never). `opening_concepts` stays.
- `crowded_openings(result, limit=CROWDED_OPENING_CONCEPTS, share=CROWDED_OPENING_SHARE)`: a date is named when it holds more than `limit` opening-balance tags **and** the day before holds fewer than `share` times as many mapped tags (`CROWDED_OPENING_SHARE = 0.5`). An adoption day, whose day before is a whole balance sheet, is quiet however many lines it tags.
- `CROWDED_OPENING_CONCEPTS` goes from 4 to 2 (a date warns with 3 or more tags). With the day before guarding against transition tables, the limit only has to keep out a stray tag or two; the margin under the fewest tags on a first-of-month end (6) grows from 2 to 4 (item 2).
- `CrowdedOpening` gains `day_before` (the day before's tag count); its text names both counts and the one cause left: "2017-04-01 holds 9 mapped balances read as opening balances, but the day before, a period end in the filing calendar, holds only 0: is 2017-04-01 a period end recorded a day early?"
- Tests (`tests/fundamentals/test_ingest.py`): the old tests moved to the new rule; a transition table larger than the limit whose day before holds the whole balance sheet is quiet (CAT's 13 vs 160 as numbers); a date at exactly half the day before is quiet, just above warns; at the limit is quiet; the ingest records instant tags per date, once per tag; the failure test (a day-early first-of-month end) warns with `day_before=0`.
- Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green.

**Step 2. Check on the stored filings.** `python -m domains.fundamentals ingest --all` from the cache prints no warning, the same counts as before. A scratch run of `extract_facts` on each company with each of the 21 first-of-month ends moved a day early in the calendar names that date, with the day before's count. Results below.

## Results

(Step 2, to fill.)

## Alternatives considered

- **Overlap with the day before** (the share of the opening date's tags that also appear the day before). On CAT's adoption days 11 of 13 and 9 of 10 tags also sit on the year end, so it separates them too, but XOM's ASC 842 balance (`OperatingLeaseLiability`) is a new line with no year-end value: a new standard's balances have no day before by nature. Counting the day before's tags does not depend on which lines are new.
- **Keep the fixed count and raise it** above CAT's 13. Every first-of-month end with fewer tags (all of today's, 6 to 12) would then never warn: the warning would be dead.
- **Compare with the calendar end's own label** (are the tags on the date the ones a balance sheet holds: cash, debt, equity?). A list of "balance-sheet tags" is a second map to keep in step with the first; the day before's count needs none.

## Product impact

None. The warning prints during `fundamentals ingest`, which the app never runs; no stored row, output, param or English text the app reads changes. `ingest.py` is not in the reading rules' import closure, so their fingerprint and version do not move. Brief questions served, changed or broken: none.

## Files to change

`domains/fundamentals/ingest.py`, `tests/fundamentals/test_ingest.py`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.
