# Backlog #671 item 2: warn when one date holds many opening balances

Issue: https://github.com/sonderbot-ar/warren/issues/671 (item 2, from the analyst's design review of #462) · Branch `backlog-671-crowded-opening` · Version v0.10.74 when merged.

Status: In progress (dec.01.2026).

## Problem

v0.10.73 (#462) stores a balance dated the first of a month, whose day before is one of the company's own period ends, without a fiscal label: it is an opening balance on the day a new standard took effect (ASC 842 on 2019-01-01, for example), not the year that ended the day before (`domains/fundamentals/ingest.py`, `is_opening_balance`).

The rule trusts the filing calendar. If a 52/53-week filer's quarter that ended on the first of a month were ever missing from the calendar while the day before was in it (another year's end), that quarter's whole balance sheet would be stored unlabelled, and nothing would say so: the ingest prints only a total count of opening balances. A standard's adoption day touches a few balance-sheet tags (leases, current liabilities); a missing quarter end touches most of them.

Item 1 of #671 (52/53-week adoption days, any day of the month) stays open: no mapped tag has such a balance today, and widening the rule risks catching one-day-off comparatives.

## Plan

**Step 0. This doc.**

**Step 1. The warning** (`domains/fundamentals/ingest.py`, `domains/fundamentals/__main__.py`):

- `IngestResult.opening_concepts`: for each opening-balance date, the set of mapped XBRL tags seen on it (a tag in two filings counts once).
- `crowded_openings(result, limit=CROWDED_OPENING_CONCEPTS)`: the dates holding more than `limit` tags, oldest first, as `CrowdedOpening(end, concepts)`, whose text names the date, the count and the likely cause.
- `fundamentals ingest` prints `warning, many opening balances on one date: …` per such date. A warning only: the command's exit code does not change, and the rows are stored as before.
- Tests (`tests/fundamentals/test_ingest.py`): at the limit is quiet and above it is named, oldest first; an opening balance in two filings counts one tag; the command prints the warning and still returns 0.
- Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green.

**Step 2. The limit, from the stored filings.** For each of the eight companies, from the cached company facts (no download): the number of mapped tags on each opening-balance date, against the number on its ordinary period ends. The limit sits above every adoption day and well below an ordinary balance sheet. Results below. Exit: `fundamentals ingest --all` from the cache prints no warning.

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

- **The limit is 4** (a date warns with 5 or more tags). The one adoption day stored has 1 tag; a lease or revenue standard touches a handful of the 16 mapped balance-sheet items at most. The issue's "about 10" would let most real balance sheets through (the medians are 6 to 11).
- **The case the warning is for.** The two 52/53-week filers have 13 quarter or year ends on the first of a month (AAPL 2017-04-01, 2017-07-01, 2023-04-01, 2023-07-01; JNJ 2012-01-01 to 2023-10-01). Each holds 6 to 12 mapped tags, so every one of them would warn if it went missing from the calendar.
- **Below the limit on purpose:** the thinnest ordinary ends (AAPL's 3-tag early dates, CAT's 4-tag ones) would not warn. None of them falls on the first of a month (AAPL's first-of-month ends hold 8 or 9 tags), and CAT closes on calendar month ends, so the case does not arise for them today.
- **Exit met:** `python -m domains.fundamentals ingest --all` from the cache prints no warning (0 lines), the same counts as before, exit 0. `python -m pytest -q`: 3194 passed, 10 skipped; ruff clean.

## Alternatives considered

- **Count facts, not tags.** The issue says "about 10 opening balances". The same balance appears in every filing that shows it, so a fact count grows with the number of filings, not with what the date is. Tags per date measure what was touched.
- **Fail the command, as a year break does.** A year break is a certain error in the labels; a crowded date is a guess about the calendar. A warning keeps every ingest green and still puts the date in front of whoever runs it.
- **Compare with the end the day before** (a share of its tags). Closer to the question, but it adds a second number that moves with how many tags each company maps; one fixed limit, checked on all eight companies, is simpler to read.

## Product impact

None. The warning prints during `fundamentals ingest`, which the app never runs; no stored row, output, param or English text the app reads changes. `ingest.py` is not in the reading rules' import closure (`reading_rules.rules_modules()`), so their fingerprint and version do not move.

## Files to change

`domains/fundamentals/ingest.py`, `domains/fundamentals/__main__.py`, `tests/fundamentals/test_ingest.py`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.
