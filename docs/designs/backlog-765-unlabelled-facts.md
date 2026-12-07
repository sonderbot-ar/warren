# Backlog #765 item 2: say when a filing's facts have no label

Issue: https://github.com/sonderbot-ar/warren/issues/765 (item 2, the PR #764 gatekeeper's idea 1) · Branch `backlog-765-unlabelled-facts` · Version v0.10.106 when merged.

Status: Done (dec.07.2026). Merged as v0.10.106 (PR #767, merge `7833559`); gatekeeper GO (3,710 passed, 10 skipped; ruff clean); CI green.

## Problem

Since v0.10.105 the facts layer finds a day's filings in `filing_labels` (`facts.SAME_DAY`) to order a 10-K or 10-Q before its own same-day amendment. That relies on every filing in `financial_facts` having a row in `filing_labels`.

Ingest keeps that true only while the SEC keeps every filing in its companyfacts document. `ingest_company` (`domains/fundamentals/ingest.py`, the write block) deletes and rewrites the company's `filing_labels` from the document it just read, but only upserts `financial_facts`: a fact already stored is never removed. So if the SEC ever drops a filing from companyfacts (a withdrawn or replaced filing), its facts stay and its label goes. Nothing says so, and on a same-day pair the dropped filing would be read in plain accession order.

A second way, found by the analyst at review: for a company whose filings moved to a successor CIK (Exxon, #573), `merge_company_facts` leaves out the predecessor's own filings dated on or after its `history_ends` (`ingest.py`, `merge_company_facts`). Facts of such a filing stored by an earlier ingest (before #573, or before the cut moved) keep their rows and lose their label, and they may sit on the same periods as the successor's. So the warning must not blame the SEC: it says the filing is not in the company facts this ingest read, and, for a successor-linked company, whether it was filed on or after the cut.

Today this never happens: a test pins it for the fixture company (`test_ingest_labels_every_filing_the_facts_hold`), and the PR #764 gatekeeper counted 0 such facts on the snapshot of dec.01.2026. This item makes the check run on real data every time, instead of once by hand.

## Plan

**Step 0. This doc.**

**Step 1. One query for filings whose facts have no label.**

- New in `domains/fundamentals/facts.py`, beside `SAME_DAY` (whose blind spot it is): `UnlabelledFiling` (frozen dataclass: `accession_no`, `form`, `filed_at`, `facts` (an int, the count of stored fact rows), `after_cut` (bool), `shares_a_day` (bool)) and `filings_without_label(conn, cik, as_of=None, cut=None)`: every (accession, form, filed_at) in `financial_facts` for the CIK with no `filing_labels` row for the same CIK and accession, the facts' own `filed_at` on or before `as_of` when given, ordered by `filed_at` then accession. The key is the triple, as `financial_facts` stores form and date per row: if one accession's facts carry two forms or dates (never seen; the SEC gives one per filing), each is its own row, so nothing is merged silently. `after_cut` is `filed_at >= cut` (the successor-linked company's `history_ends`; always false without one). `shares_a_day` is true when another filing of the CIK (labelled, or another unlabelled one) has the same date, public by `as_of`: the only case where the same-day order could read the pair wrongly (analyst idea).
- Tests (`tests/fundamentals/test_unlabelled_facts.py`): the fixture company has none; a filing whose label row is deleted is listed with its form, date and fact count; `as_of` before its filing date hides it (point-in-time); another CIK's label does not count; the order is by date then accession; `after_cut` and `shares_a_day` both ways.
- Exit: tests green.

**Step 2. Ingest warns.**

- `IngestResult` gains `filings_without_label: list[UnlabelledFiling]` (`field(default_factory=list)`), filled in `ingest_company` inside the write transaction right after the labels are rewritten (`as_of=None`: every stored filing; `cut=successor_since`). `ingest.py` imports it from `facts.py` (same package, no cycle: `facts.py` does not import `ingest.py`).
- `python -m domains.fundamentals ingest` prints one line per filing, indented like the neighbouring warnings, per company under `--all`: `warning, facts with no filing label (not in the company facts read today): <accession> <form> filed <date>, <n> facts`, plus `; filed on or after the history cut <date>, so the predecessor's own filing, which this ingest left out (its figures stay stored and read)` when `after_cut`, and `; shares its day with another filing` when `shares_a_day`. Facts are never removed, so the line repeats on every later ingest until the facts are dealt with; that is intended. A warning only: the exit code is unchanged, as for crowded opening balances (#671), because nothing read is wrong until such a filing shares a day with another.
- Tests: with the fixture company (`ingested`, `FakeEdgar`), a re-ingest from a copy of the document whose rows of one accession are removed lists it (its facts stay, as today), and the command prints the line and still exits 0; an ordinary ingest lists none.
- Exit: tests green.

**Step 3. The quality report says it.**

- `QualityReport` gains `unlabelled_filings`, from `filings_without_label(conn, cik, as_of, cut)` at the report's date (`cut` the universe row's `history_ends` when the company is successor-linked). The summary gains "Filings whose facts have no label: N (see below)", after the nested-period line, and a last section lists each with a per-accession EDGAR folder link (built as `_misdating_line` builds it), the same two notes as the ingest line, and what it means: the same-day order cannot see these filings, so check whether the SEC withdrew them; re-ingesting does not remove their facts.
- Tests: the summary line and the section on a report with one unlabelled filing; "None." on the fixture company.
- Exit: tests green.

**Step 4. Results on the eight companies.** Restore the snapshot, call `filings_without_label` for every Phase 1 CIK from a short Python snippet (Exxon with its cut), look up by name the Exxon Q2 2026 10-Q the universe note says is missing from the predecessor's company facts, and record the counts in *Results* below. Expected 0.

**Not covered (stated, not fixed).** A single fact the SEC removes from a filing it still lists stays stored and is not flagged: the filing keeps its label. Catching that needs a per-fact comparison against the document on every ingest, which nothing has asked for.

## Alternatives considered

- **Delete the facts of a filing the SEC dropped.** Would keep the two tables in step, but would change stored history behind runs that read those facts and break the reproduce-to-the-cent invariant for them. Detection first; deleting is a decision for later, once a real case exists.
- **Keep labels for dropped filings (upsert instead of delete-and-rewrite).** The label would then describe a filing the SEC no longer gives, from an older document, and a stale label is worse than a missing one that is reported.
- **Fail the ingest command.** Too strong for something that changes no number today; a label problem that does (#310) fails, this one warns.
- **Have `SAME_DAY` also read `financial_facts`.** Would see a dropped filing's date but not its SEC fy/fp, which the order needs (#719); it also makes the facts query slower on every call for a case that has never happened.

## Files to change

- `domains/fundamentals/facts.py`, `domains/fundamentals/ingest.py`, `domains/fundamentals/__main__.py`, `domains/fundamentals/quality.py`.
- New: `tests/fundamentals/test_unlabelled_facts.py`.
- On merge: `docs/versions.md`, `docs/team-sync.md`. The build plan has no row for backlog items.

## Results (dec.07.2026, snapshot of dec.01.2026)

| Company | Filings with stored figures | Filing labels | Filings with no label |
|---|---|---|---|
| AAPL | 71 | 71 | 0 |
| MSFT | 69 | 69 | 0 |
| WMT | 70 | 70 | 0 |
| KO | 71 | 71 | 0 |
| PG | 70 | 70 | 0 |
| JNJ | 70 | 70 | 0 |
| CAT | 70 | 70 | 0 |
| XOM (with its cut, 2026-08-03) | 71 | 71 | 0 |

Exxon's Q2 2026 10-Q (`0000034088-26-000093`, filed 2026-08-03, the joint filing the universe note says the predecessor's company facts lack) is read from the successor's document and has its label, with its 55 stored figures. So the check finds nothing today, as expected; it now runs on every ingest and every quality report.

## Design review (dec.07.2026)

- **Explainer**: nine points. (1) the key is (accession, form, filed_at), `facts` is a count, `as_of` compares the facts' `filed_at`: said in Step 1. (2) the successor cut as a second cause: see the analyst. (3) the warning repeats on later ingests: said in Step 2. (4) where it is filled and the new import: said. (5) the test fixture: `ingested` and `FakeEdgar`. (6) indentation and `--all`: said. (7) the section's place and link: said. (8) Step 4's method and where the count goes: said. (9) the test and the dec.01 count are cited from the PR #764 review; the test is `tests/fundamentals/test_same_day_facts.py::test_ingest_labels_every_filing_the_facts_hold`.
- **Analyst**: accept with changes. (1) the cause can be Warren's own successor cut, not the SEC: taken, neutral wording and an `after_cut` note. (2) companyfacts does drop filings (Exxon's Q2 2026 10-Q, `universe.csv`): taken, looked up in Step 4. (3) the single-fact blind spot: stated above. (4) no false flags from form filtering, since labels and facts use one `FORMS`: noted. (5) mark filings that share a day: taken as `shares_a_day`.
- Professor not run: no method or number.

## PR review (dec.07.2026)

- **Gatekeeper: GO.** 3,710 passed, 10 skipped; ruff clean; the reading-rules fingerprint matches its log row under v18; both queries filter on `filed_at <= as_of`. Notes: (1) the ingest command reads the cut from the universe row it ingests, the report looks the ticker up again (`quality._history_cut`); same value today, kept, as the report has no company object passed in. (2) "the predecessor's own filing, not read" was wrong, since its figures stay stored and read: fixed to "which this ingest left out (its figures stay stored and read)".

## Product impact

None. The ingest command's output and the data-quality report gain a line; no call the app reads, field, code, English text or number changes. No brief question is served, changed or broken.

## Data

Step 4 reads the snapshot; no download is needed.
