# Backlog #675 items 1 and 2: tell an adoption day from a balance sheet recorded a day early

Issue: https://github.com/sonderbot-ar/warren/issues/675 (items 1 and 2, from the design review of #671 item 2) · Branch `backlog-675-opening-share` · Version v0.10.75 when merged.

Status: In progress (dec.01.2026). Steps 0–2 built; design review done (below); PR #677 open, gatekeeper GO (notes 1–3 fixed: a doubled test comment, the share constant's comment, this line; note 4, one set of tags per instant date, is fine at eight companies).

## Problem

v0.10.74 (#671 item 2) made `fundamentals ingest` warn when more than 4 distinct mapped tags on one date are read as opening balances (`domains/fundamentals/ingest.py`, `crowded_openings`, `CROWDED_OPENING_CONCEPTS = 4`). A *mapped tag* is a us-gaap instant tag in `concept_map.csv` or `concept_map_reported.csv` that applies to the company, kept after the ingest's form, unit, scope and future-period checks. The warning is for one failure: a period that ended on the first of a month (X) recorded in the filing calendar a day early (X-1), so the whole balance sheet dated X is stored without a label.

Two weaknesses came out of its review (#675):

1. **A transition table would warn falsely (item 1, analyst).** A count cannot tell a whole balance sheet from a filing that tags its adoption-day transition table line by line. Caterpillar's 10-Qs tag 13 us-gaap balances on its ASC 606 day (2018-01-01) and 10 on its ASC 842 day (2019-01-01). None is mapped today; mapped later, they would warn.
2. **The margin is thin (item 2, analyst).** The 21 first-of-month period ends stored today hold 6 to 12 mapped tags, 2 above the limit.

The day before tells the two apart, and the rules say why (professor):

- A 10-Q shows the balance sheet at the end of the previous fiscal year beside the current quarter (SEC Regulation S-X Rule 10-01(c)(1)), so the year end before an adoption day is always tagged in full.
- ASC 606, 842 and 326 book the transition as a cumulative-effect adjustment at the date of initial application (ASC 606-10-65-1, ASC 842-10-65-1 with ASU 2018-11, ASC 326-10-65-1): only the lines that change are restated on that day.
- In the failure, the day before (X-1) is a date no filing reports a balance on: the balance sheet is on X.

Measured on the snapshot of nov.30.2026 (`warren-20261130T202325Z`), from the cached company facts with the ingest's own counts (`extract_facts`, Step 2):

| Date | What it is | Mapped tags on it | Mapped tags the day before |
|---|---|---|---|
| XOM 2019-01-01 | ASC 842 adoption (operating lease liability) | 1 | 11 |
| AAPL 4, KO 8, JNJ 9 first-of-month own ends, each moved a day early | the failure | 6 to 12 | 0 |

Mapped tags are thin on adoption days today, so the all-us-gaap counts show how a fuller map would behave (scratch count, us-gaap instants in 10-Qs and 10-Ks, no scope or unit check): CAT 2018-01-01 holds 13 against 160 the day before (11 of the 13 among them), CAT 2019-01-01 10 against 189 (9 of 10), XOM 2019-01-01 3 against 92. Mapping a transition line adds it to both sides, because the same line sits on the year end (analyst: CAT's 13 mapped would make the year end about 18, not 7).

## Plan

**Step 0. This doc.**

**Step 1. Compare with the day before** (`domains/fundamentals/ingest.py`; `domains/fundamentals/__main__.py` unchanged, it prints `str(crowded)`):

- `IngestResult.instant_concepts`: for every instant date (ISO string), the set of mapped us-gaap tags on it, recorded at the same point as `opening_concepts`: after the form, unit, scope and future-period checks, before the duplicate check, never `dei`. A tag in two filings counts once. `opening_concepts` stays.
- `crowded_openings(result, limit=CROWDED_OPENING_CONCEPTS, share=CROWDED_OPENING_SHARE)` names an opening date X when

  `count(X) > limit` and `count(X − 1 day) < share × count(X)`

  with `CROWDED_OPENING_SHARE = 0.5`. An adoption day stays quiet while its year end holds at least half as many mapped tags as the transition table; it warns only if the table tags more than twice the lines the year end does, which a cumulative-effect adjustment of part of the balance sheet does not.
- `CROWDED_OPENING_CONCEPTS` goes from 4 to 2 (a date warns with 3 or more tags). With the day before guarding against transition tables, the limit only has to keep out a stray tag or two on a new standard's own line (XOM's one). The margin under the fewest tags on a first-of-month end (6) grows from 2 to 4 (item 2). 1 would make two stray new-standard tags with an empty day before warn; 3 would cut the margin to 3 for nothing.
- `CrowdedOpening` gains `day_before` (the day before's tag count); its text names both counts and the cause: "2017-04-01 holds 8 mapped balances read as opening balances, but the day before, a period end in the filing calendar, holds only 0: is 2017-04-01 a period end recorded a day early?" The transition-table cause in v0.10.74's text is dropped: the share test now answers it, and a table more than twice its year end is not a real adoption day.
- Tests (`tests/fundamentals/test_ingest.py`): the old tests moved to the new rule; a transition table above the limit whose day before is far larger is quiet (CAT's 13 against 160, XOM's year end of 11); with 10 opening tags, 5 the day before (exactly half) is quiet and 4 warns; with 7, 3 warns and 4 does not; tags two days before or on the date itself are not the day before; the ingest records instant tags per date, once per tag, the year end among them; the failure test (a day-early first-of-month end) warns with `day_before=0`.
- Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green.

**Step 2. Check on the stored filings.** (1) `python -m domains.fundamentals ingest --all` from the cache prints no warning and the same counts as before. (2) A scratch script (in the session's scratchpad, not committed) runs `extract_facts` on each company's cached facts with one first-of-month calendar entry at a time moved a day earlier (the calendar only; the facts as filed) and calls `crowded_openings`. Exit: (1) quiet, and each of the 21 moved ends named.

## Results

- **As filed, no warning.** `ingest --all` from the cache: 0 warning lines, 0 new facts, the same counts as v0.10.74, exit 0. The only opening date on any company is XOM 2019-01-01 (1 tag, 11 the day before).
- **Every simulated failure warns**, each with `day_before = 0`: AAPL 2017-04-01 (8), 2017-07-01 (8), 2023-04-01 (9), 2023-07-01 (9); KO 2010-10-01, 2011-04-01, 2011-07-01 (8 each), 2016-04-01, 2016-07-01 (9), 2021-10-01, 2022-04-01, 2022-07-01 (11); JNJ 2012-01-01 (8), 2012-04-01, 2012-07-01 (6), 2017-01-01 (11), 2017-10-01, 2018-04-01, 2018-07-01 (6), 2023-01-01 (12), 2023-10-01 (7). Fewest 6, so the margin over the limit is 4. The analyst reproduced the same 21 independently.
- `python -m pytest -q tests/fundamentals/test_ingest.py`: 106 passed; ruff clean.

**Limits.**
- The rule assumes X-1 holds no balance in the failure. A filing whose duration facts end on X-1 while its balance sheet is split between X-1 and X would raise `day_before` and could keep it quiet. Among the eight companies' 10-Ks and 10-Qs, no filing has its most common balance-sheet date within 7 days of its own period end without being that end (analyst), so this is theoretical today.
- Only facts without an XBRL axis reach the company facts the ingest reads. A filer that tags its transition table on members such as "Cumulative Effect, Period of Adoption, Adjustment" (the DQC_0233 pattern) never reaches this check; that is why only some filers, like CAT, show adoption-day balances at all (professor).

## Review notes

Design review dec.01.2026, all three GO with changes, no blockers:

- **Explainer**, 13 points. Taken: the rule as an inequality; the tests' wording (half of the date's count, not of the day before); the bound on a transition table (quiet while its year end holds at least half as many tags); the counts now come from the ingest itself (6 to 12, not the scratch 7 to 13); "mapped" defined; why 2 and not 1 or 3; why the transition-table cause leaves the text; where the recording happens; Step 2's exit and what the simulation moves; the status line.
- **Analyst**, GO with changes. Reproduced the baseline (no warning) and all 21 failures. Taken: XOM's year end holds 11 mapped tags with the ingest's filters, not 12 (doc and test comment fixed); the split-balance-sheet limit; Results quote the code's own (concepts, day_before) pairs. Confirmed that mapping transition lines raises both sides.
- **Professor**, GO with changes. Taken: the inequality; the evidence on mapped counts first; Reg S-X 10-01(c)(1) and the three transition paragraphs as the reason the day before is full; facts on an axis never reach this check. The idea of a lesson on the date of initial application, with CAT's ASC 606 day, is for the desk lesson and #675 item 3.

## Alternatives considered

- **Overlap with the day before** (the share of the opening date's tags that also appear the day before). On CAT's adoption days 11 of 13 and 9 of 10 tags also sit on the year end, so it separates them too, but XOM's ASC 842 balance (`OperatingLeaseLiability`) is a new line with no year-end value: a new standard's balances have no day before by nature. Counting the day before's tags does not depend on which lines are new.
- **Keep the fixed count and raise it** above CAT's 13. Every first-of-month end with fewer tags (all of today's, 6 to 12) would then never warn: the warning would be dead.
- **Compare with a list of balance-sheet tags** (are the tags on the date the ones a balance sheet holds: cash, debt, equity?). A second list to keep in step with the map; the day before's count needs none.

## Product impact

None. The warning prints during `fundamentals ingest`, which the app never runs; no stored row, output, param or English text the app reads changes. `ingest.py` is not in the reading rules' import closure, so their fingerprint and version do not move. Brief questions served, changed or broken: none.

## Files to change

`domains/fundamentals/ingest.py`, `tests/fundamentals/test_ingest.py`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.
