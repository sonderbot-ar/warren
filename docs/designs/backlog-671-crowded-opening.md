# Backlog #671 item 2: warn when one date holds many opening balances

Issue: https://github.com/sonderbot-ar/warren/issues/671 (item 2, from the analyst's design review of #462) · Branch `backlog-671-crowded-opening` · Version v0.10.74 when merged.

Status: Done (dec.01.2026). Merged as v0.10.74 (PR #674, merge `676efcb`); gatekeeper GO, CI green. Item 1 of #671 stays open; review follow-ups in #675.

## Problem

v0.10.73 (#462) stores a balance dated the first of a month, whose day before is one of the company's own period ends, without a fiscal label: it is an opening balance on the day a new standard took effect (ASC 842 on 2019-01-01, for example), not the year that ended the day before (`domains/fundamentals/ingest.py`, `is_opening_balance`).

The rule trusts the filing calendar. If a period that ended on the first of a month (X) were recorded in the calendar a day early (X-1, the filing's own end voted wrong) while X itself is missing, that period's whole balance sheet would be stored unlabelled, and nothing would say so: the ingest prints only a total count of opening balances. No other way trips the rule today: no two own ends of the eight companies are less than 30 days apart, and dropping each of the 21 first-of-month ends from the calendar in turn makes none of them an opening balance (analyst). An adoption day usually holds a few mapped tags (XOM's 2019-01-01 holds one); a filing that tags its transition table line by line under ASC 606-10-65-1(i) or ASC 842's transition disclosures can hold more (professor), so the warning names both causes.

Item 1 of #671 (52/53-week adoption days, any day of the month) stays open: no mapped tag has such a balance today, and widening the rule risks catching one-day-off comparatives.

## Plan

**Step 0. This doc.**

**Step 1. The warning** (`domains/fundamentals/ingest.py`, `domains/fundamentals/__main__.py`):

- `IngestResult.opening_concepts`: for each opening-balance date (ISO string), the set of mapped us-gaap instant tags seen on it, counted before the duplicate check (a tag in two filings counts once). Cover-page (`dei`) facts never count.
- `crowded_openings(result, limit=CROWDED_OPENING_CONCEPTS)`: the dates holding more than `limit` tags, oldest first, as `CrowdedOpening(end, concepts)` (`concepts` is the count), whose text names the date, the count and both causes to check: a period end recorded a day early, or a transition table tagged line by line.
- `fundamentals ingest` prints `warning, many opening balances on one date: …` per such date, under the company's summary line. A warning only: the command's exit code does not change, and the rows are stored as before.
- Tests (`tests/fundamentals/test_ingest.py`): at the limit is quiet and above it is named, oldest first; an opening balance in two filings counts one tag; the command prints the warning and still returns 0; a first-of-month end recorded a day early makes its balances opening balances, and 6 tags (the fewest on any first-of-month end today) warn.
- Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green.

**Step 2. The limit, from the stored filings.** For each of the eight companies, from the cached company facts (`data/raw/`, restored with the snapshot; `ingest --all` without `--refresh` downloads nothing new), with a scratch script that runs `extract_facts` and counts distinct tags per date over all filings together: the number of mapped tags on each opening-balance date, against the number on its ordinary period ends. The limit sits above every adoption day and well below an ordinary balance sheet. Results below. Exit: `fundamentals ingest --all` from the cache prints no warning.

## Results

Measured on the snapshot of nov.30.2026 (`warren-20261130T202325Z`), from the cached company facts, mapped tags only, all filings together:

| Company | Opening-balance dates (tags) | Tags on an ordinary period end: min / median / max | Ends above 4 tags |
|---|---|---|---|
| AAPL | none | 3 / 9 / 11 | 96% of 70 |
| MSFT | none | 6 / 10 / 13 | 100% of 69 |
| WMT | none | 7 / 8 / 10 | 100% of 69 |
| KO | none | 7 / 11 / 18 | 100% of 70 |
| PG | none | 7 / 8 / 15 | 100% of 69 |
| JNJ | none | 6 / 7 / 12 | 100% of 70 |
| CAT | none | 4 / 6 / 10 | 74% of 70 |
| XOM | 2019-01-01 (1, ASC 842's operating lease liabilities) | 7 / 8 / 13 | 100% of 70 |

- **The limit is 4** (a date warns with 5 or more tags). The one adoption day stored has 1 tag; a lease or revenue standard touches a handful of the 16 mapped balance-sheet items at most. The "16" is the number of distinct instant `canonical_name`s in `concept_map.csv` (27 tags). The issue's "about 10" would let most real balance sheets through (the medians are 6 to 11).
- **The case the warning is for.** Three companies have 21 period ends on the first of a month (AAPL 4: 2017-04-01, 2017-07-01, 2023-04-01, 2023-07-01; KO 8, 2010-10-01 to 2022-07-01; JNJ 9, 2012-01-01 to 2023-10-01; KO's added by the analyst). Each holds 6 to 12 mapped tags, so every one would warn if recorded a day early. The margin over the limit is 2 tags (#675 item 2).
- **Calibrated on one adoption day** (professor). The limit rests on XOM's single stored adoption day. CAT's 10-Qs tag 13 balances on its ASC 606 day and 10 on its ASC 842 day, none mapped today (analyst); a future company that tags mapped totals that way would warn falsely. Acceptable for a warning that changes nothing; #675 item 1 keeps the share-of-the-day-before alternative.
- **Below the limit on purpose:** the thinnest ordinary ends (AAPL's 3-tag early dates, CAT's 4-tag ones) would not warn. None of them falls on the first of a month (AAPL's first-of-month ends hold 8 or 9 tags), and CAT closes on calendar month ends, so the case does not arise for them today.
- **Exit met:** `python -m domains.fundamentals ingest --all` from the cache prints no warning (0 lines), the same counts as before, exit 0. `python -m pytest -q`: 3194 passed, 10 skipped; ruff clean.

## Review notes

Design review dec.01.2026, all three GO or GO with changes:

- **Explainer**, 8 gaps: what counts as a tag, `concepts` as a count, ISO keys, how the table was measured, where "16" comes from, the cache, where the warning prints. All answered above. The 3- and 4-tag ordinary ends that would not warn are not first-of-month ends, so cannot hit this case (Results).
- **Analyst**, GO with changes. Blocker taken: the Problem said the day before could be "another year's end"; the only real cause is an end recorded a day early, now in the Problem, the docstring and the warning text. Taken: KO's 8 first-of-month ends (21 in all, fewest tags 6), the margin of 2, CAT's adoption-day tagging as a possible false alarm, and a test of the failure case itself. The share-of-the-day-before alternative is #675 item 1.
- **Professor**, GO with changes. Taken: adoption-day transition tables can tag many lines (ASC 606-10-65-1(i), ASC 842 transition disclosures), the limit is calibrated on one adoption day, and the warning names both causes. The student lesson idea is #675 item 3.

## Alternatives considered

- **Count facts, not tags.** The issue says "about 10 opening balances". The same balance appears in every filing that shows it, so a fact count grows with the number of filings, not with what the date is. Tags per date measure what was touched.
- **Fail the command, as a year break does.** A year break is a certain error in the labels; a crowded date is a guess about the calendar. A warning keeps every ingest green and still puts the date in front of whoever runs it.
- **Compare with the end the day before** (a share of its tags). Closer to the question, but it adds a second number that moves with how many tags each company maps; one fixed limit, checked on all eight companies, is simpler to read.

## Product impact

None. The warning prints during `fundamentals ingest`, which the app never runs; no stored row, output, param or English text the app reads changes. `ingest.py` is not in the reading rules' import closure (`reading_rules.rules_modules()`), so their fingerprint and version do not move.

## Files to change

`domains/fundamentals/ingest.py`, `domains/fundamentals/__main__.py`, `tests/fundamentals/test_ingest.py`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.
